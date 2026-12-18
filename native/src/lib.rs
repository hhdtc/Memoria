//! Retrieval kernels for a single immutable, already-filtered Memoria snapshot.
#![forbid(unsafe_code)]
use memchr::memmem::Finder;
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::PyBytes;
use std::collections::HashMap;

mod routes;
use routes::TagGraph;

type Buffers<'py> = (Bound<'py, PyBytes>, Bound<'py, PyBytes>);

// Python lowercases before calling this function. Slice UTF-8 on code point
// boundaries to reproduce memory.tokens, including a single Han character.
fn tokenize(text: &str, mut emit: impl FnMut(&str)) {
    let bytes = text.as_bytes();
    let mut pos = 0;
    while pos < text.len() {
        let start = pos;
        if bytes[pos].is_ascii() {
            while pos < text.len()
                && (bytes[pos].is_ascii_alphanumeric() || matches!(bytes[pos], b'_' | b'+' | b'#'))
            {
                pos += 1;
            }
            if pos == start {
                pos += 1;
            } else {
                emit(&text[start..pos]);
            }
        } else {
            // Each character in this Han range occupies three bytes in UTF-8.
            let mut chars = text[start..].chars();
            let first = chars.next().unwrap();
            pos += first.len_utf8();
            if !('一'..='鿿').contains(&first) {
                continue;
            }
            for ch in chars.take_while(|c| ('一'..='鿿').contains(c)) {
                pos += ch.len_utf8();
                emit(&text[pos - 6..pos]);
            }
            if pos - start == 3 {
                emit(&text[start..pos]);
            }
        }
    }
}

#[pyclass(frozen)]
struct LexicalIndex {
    postings: HashMap<String, Vec<(usize, u32)>>,
    lengths: Vec<f64>,
    exact: Vec<String>,
}

impl LexicalIndex {
    fn build(rows: Vec<(String, String)>) -> Self {
        let mut postings: HashMap<String, Vec<(usize, u32)>> = HashMap::new();
        let mut lengths = Vec::with_capacity(rows.len());
        let mut exact = Vec::with_capacity(rows.len());
        for (i, (weighted, raw)) in rows.into_iter().enumerate() {
            exact.push(raw);
            let mut size = 0usize;
            tokenize(&weighted, |word| {
                size += 1;
                // Source rows arrive in order, so repeated words only touch
                // the tail. Avoid a second map and per-occurrence allocations.
                if let Some(list) = postings.get_mut(word) {
                    if let Some((row, count)) = list.last_mut() {
                        if *row == i {
                            *count += 1;
                            return;
                        }
                    }
                    list.push((i, 1));
                } else {
                    postings.insert(word.to_owned(), vec![(i, 1)]);
                }
            });
            lengths.push(size as f64);
        }
        let avg = (lengths.iter().sum::<f64>() / lengths.len().max(1) as f64).max(1.);
        for size in &mut lengths {
            *size = 1.2 * (0.25 + 0.75 * (*size) / avg);
        }
        Self {
            postings,
            lengths,
            exact,
        }
    }

    fn score(&self, q: &str, words: &[String]) -> (Vec<u8>, Vec<u8>) {
        let n = self.lengths.len();
        let mut scores = vec![0f64; n];
        for word in words {
            if let Some(list) = self.postings.get(word) {
                let idf = ((n as f64 + 1.) / (list.len() as f64 + 0.5)).ln();
                for &(i, tf) in list {
                    let tf = tf as f64;
                    scores[i] += idf * tf * 2.2 / (tf + self.lengths[i]);
                }
            }
        }
        let finder = Finder::new(q.as_bytes());
        // Every exact match of consecutive Han characters also matches each
        // overlapping bigram. Only scan rows of the rarest necessary bigram.
        // Partial ASCII terms and single characters require the full scan.
        let mut exact = vec![0u8; n];
        let mut rarest: Option<&[(usize, u32)]> = None;
        let mut last_han = false;
        for (i, ch) in q.char_indices() {
            let han = ('一'..='鿿').contains(&ch);
            if han && last_han {
                let Some(rows) = self.postings.get(&q[i - 3..i + 3]) else {
                    return (to_bytes(scores), exact);
                };
                if rarest.is_none_or(|prev| rows.len() < prev.len()) {
                    rarest = Some(rows);
                }
            }
            last_han = han;
        }
        let matched = |i: usize| u8::from(finder.find(self.exact[i].as_bytes()).is_some());
        if let Some(rows) = rarest {
            for &(i, _) in rows {
                exact[i] = matched(i);
            }
        } else {
            for (i, flag) in exact.iter_mut().enumerate() {
                *flag = matched(i);
            }
        }
        (to_bytes(scores), exact)
    }
}

fn to_bytes(values: Vec<f64>) -> Vec<u8> {
    values.into_iter().flat_map(f64::to_ne_bytes).collect()
}

#[pymethods]
impl LexicalIndex {
    #[new]
    fn new(py: Python<'_>, rows: Vec<(String, String)>) -> Self {
        py.detach(move || Self::build(rows))
    }

    fn search<'py>(&self, py: Python<'py>, q: String, words: Vec<String>) -> Buffers<'py> {
        let (scores, exact) = py.detach(|| self.score(&q, &words));
        (PyBytes::new(py, &scores), PyBytes::new(py, &exact))
    }
}

#[pymodule]
fn memoria_native(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add("API_VERSION", 1)?;
    m.add_class::<LexicalIndex>()?;
    m.add_class::<TagGraph>()
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn runs() {
        let mut words = vec![];
        tokenize("日本語😀a_z#3+c，水🌞한글語12", |s| {
            words.push(s.to_owned())
        });
        assert_eq!(words, ["日本", "本語", "a_z#3+c", "水", "語", "12"]);
    }
    #[test]
    fn repeated_terms_and_exact_match() {
        let idx = LexicalIndex::build(vec![
            ("词 词 文本".into(), "文本".into()),
            ("xyz".into(), "xyz".into()),
        ]);
        assert_eq!(idx.postings["词"], [(0, 2)]);
        let (bm, exact) = idx.score("本", &["词".into()]);
        assert!(f64::from_ne_bytes(bm[..8].try_into().unwrap()) > 0.);
        assert_eq!(exact, [1, 0]);
    }
}
