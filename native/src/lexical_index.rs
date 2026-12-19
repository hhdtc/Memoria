//! BM25 postings and literal substring matching for the same ordered chunks.

use crate::buffers;
use memchr::memmem::Finder;
use pyo3::types::PyBytes;
use pyo3::{pyclass, pymethods, Bound, PyResult, Python};
use std::collections::HashMap;
use std::ops::RangeInclusive;

const HAN: RangeInclusive<char> = '一'..='鿿';
// Each character in this range occupies three bytes in UTF-8.
const HAN_BYTES: usize = 3;

// Python lowercases first. Match memory.tokens, including isolated Han characters.
fn tokenize(text: &str, mut emit: impl FnMut(&str)) {
    let bytes = text.as_bytes();
    let mut position = 0;
    while position < bytes.len() {
        let start = position;
        if bytes[start].is_ascii() {
            while position < bytes.len()
                && (bytes[position].is_ascii_alphanumeric()
                    || matches!(bytes[position], b'_' | b'+' | b'#'))
            {
                position += 1;
            }
            if position == start {
                position += 1;
            } else {
                emit(&text[start..position]);
            }
            continue;
        }

        let mut chars = text[start..].chars();
        let first = chars
            .next()
            .expect("the remaining UTF-8 suffix is nonempty");
        position += first.len_utf8();
        if !HAN.contains(&first) {
            continue;
        }
        for ch in chars.take_while(|ch| HAN.contains(ch)) {
            position += ch.len_utf8();
            emit(&text[position - 2 * HAN_BYTES..position]);
        }
        if position - start == HAN_BYTES {
            emit(&text[start..position]);
        }
    }
}

struct Posting {
    row: usize,
    frequency: usize,
}

type Postings = HashMap<String, Vec<Posting>>;

/// An immutable index of lowercased (weighted text, exact-match text) pairs.
#[pyclass(frozen)]
pub(super) struct LexicalIndex {
    postings: Postings,
    length_penalties: Vec<f64>,
    texts: Vec<String>,
}

impl LexicalIndex {
    fn build(rows: Vec<(String, String)>) -> Self {
        let mut postings = Postings::new();
        let mut lengths = Vec::with_capacity(rows.len());
        let mut texts = Vec::with_capacity(rows.len());
        for (row, (weighted, raw)) in rows.into_iter().enumerate() {
            texts.push(raw);
            let mut size = 0_usize;
            tokenize(&weighted, |word| {
                size += 1;
                // Rows arrive in order. Only the last posting can belong to this row.
                let posting = Posting { row, frequency: 1 };
                if let Some(list) = postings.get_mut(word) {
                    match list.last_mut() {
                        Some(last) if last.row == row => last.frequency += 1,
                        _ => list.push(posting),
                    }
                } else {
                    postings.insert(word.to_owned(), vec![posting]);
                }
            });
            lengths.push(size as f64);
        }
        let average = (lengths.iter().sum::<f64>() / lengths.len().max(1) as f64).max(1.0);
        for length in &mut lengths {
            *length = 1.2 * (0.25 + 0.75 * *length / average);
        }
        Self {
            postings,
            length_penalties: lengths,
            texts,
        }
    }

    fn scores(&self, words: &[String]) -> Vec<f64> {
        let count = self.texts.len();
        let mut scores = vec![0.0; count];
        for word in words {
            let Some(list) = self.postings.get(word) else {
                continue;
            };
            let idf = ((count as f64 + 1.0) / (list.len() as f64 + 0.5)).ln();
            for posting in list {
                let frequency = posting.frequency as f64;
                scores[posting.row] +=
                    idf * frequency * 2.2 / (frequency + self.length_penalties[posting.row]);
            }
        }
        scores
    }

    fn exact_matches(&self, query: &str) -> Vec<u8> {
        // Every exact match must contain each Han bigram. A missing bigram
        // rules out all matches, otherwise only scan the rarest posting list.
        let mut matches = vec![0; self.texts.len()];
        let mut rarest: Option<&[Posting]> = None;
        let mut previous_is_han = false;
        for (offset, ch) in query.char_indices() {
            let is_han = HAN.contains(&ch);
            if is_han && previous_is_han {
                let bigram = &query[offset - HAN_BYTES..offset + HAN_BYTES];
                let Some(rows) = self.postings.get(bigram) else {
                    return matches;
                };
                if rarest.is_none_or(|previous| rows.len() < previous.len()) {
                    rarest = Some(rows);
                }
            }
            previous_is_han = is_han;
        }

        let finder = Finder::new(query.as_bytes());
        let contains_query =
            |row: usize| u8::from(finder.find(self.texts[row].as_bytes()).is_some());
        if let Some(rows) = rarest {
            for posting in rows {
                matches[posting.row] = contains_query(posting.row);
            }
        } else {
            // Partial ASCII terms and single characters require the full scan.
            for (row, flag) in matches.iter_mut().enumerate() {
                *flag = contains_query(row);
            }
        }
        matches
    }
}

// Keep the Python API's positional pair of NumPy-compatible buffers.
type SearchOutput<'py> = (Bound<'py, PyBytes>, Bound<'py, PyBytes>);

#[pymethods]
impl LexicalIndex {
    #[new]
    fn new(py: Python<'_>, rows: Vec<(String, String)>) -> Self {
        py.detach(move || Self::build(rows))
    }

    /// Return native float64 BM25 scores and one exact-match byte per chunk.
    fn search<'py>(
        &self,
        py: Python<'py>,
        q: &str,
        words: Vec<String>,
    ) -> PyResult<SearchOutput<'py>> {
        let (scores, matches) = py.detach(|| (self.scores(&words), self.exact_matches(q)));
        Ok((buffers::scores(py, &scores)?, PyBytes::new(py, &matches)))
    }
}

#[cfg(test)]
mod tests {
    use super::LexicalIndex;

    #[test]
    fn splits_mixed_scripts_at_character_boundaries() {
        let mut words = Vec::new();
        super::tokenize("日本語😀a_z#3+c，水🌞한글語12", |word| {
            words.push(word.to_owned());
        });
        assert_eq!(words, ["日本", "本語", "a_z#3+c", "水", "語", "12"]);
    }

    #[test]
    fn repeated_terms_and_exact_matches_are_independent() {
        let index = LexicalIndex::build(vec![
            ("词 词 文本".into(), "文本".into()),
            ("xyz".into(), "xyz".into()),
        ]);
        assert_eq!(index.postings["词"].len(), 1);
        assert_eq!(index.postings["词"][0].frequency, 2);
        assert!(
            index.scores(&["词".into()])[0] > 0.0,
            "weighted terms affect BM25"
        );
        assert_eq!(index.exact_matches("词"), [0, 0]);
        assert_eq!(index.exact_matches("本"), [1, 0]);
    }

    #[test]
    fn checks_full_substring_after_bigram_filtering() {
        let index = LexicalIndex::build(vec![
            ("甲乙丙".into(), "甲乙丙".into()),
            ("甲乙 乙丙".into(), "甲乙 乙丙".into()),
        ]);
        assert_eq!(index.exact_matches("甲乙丙"), [1, 0]);
        assert_eq!(index.exact_matches("甲乙丁"), [0, 0]);
    }
}
