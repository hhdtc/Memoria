use super::*;

type Paths = HashMap<String, (f64, Vec<String>)>;
type Output<'py> = (Bound<'py, PyBytes>, Paths);

#[pyclass(frozen)]
pub(super) struct TagGraph {
    names: Vec<String>,
    ids: HashMap<String, usize>,
    docs: Vec<Vec<usize>>,
    edges: Vec<Vec<(usize, f64)>>,
    size: usize,
}

impl TagGraph {
    fn build(rows: Vec<Vec<String>>) -> Self {
        let size = rows.len();
        let mut ids = HashMap::new();
        let mut names = vec![];
        let mut docs: Vec<Vec<usize>> = vec![];
        let mut edges: Vec<Vec<(usize, usize)>> = vec![];
        let mut slots = HashMap::new();
        for (i, row) in rows.into_iter().enumerate() {
            let tags: Vec<usize> = row
                .into_iter()
                .map(|name| {
                    let t = *ids.entry(name.clone()).or_insert_with(|| {
                        names.push(name);
                        docs.push(Vec::new());
                        edges.push(Vec::new());
                        names.len() - 1
                    });
                    docs[t].push(i);
                    t
                })
                .collect();
            for &t in &tags {
                for &u in &tags {
                    if t == u {
                        continue;
                    }
                    let j = *slots.entry((t, u)).or_insert_with(|| {
                        edges[t].push((u, 0));
                        edges[t].len() - 1
                    });
                    edges[t][j].1 += 1;
                }
            }
        }
        // Stable on equal counts, matching Counter.most_common insertion order.
        let edges = edges
            .into_iter()
            .enumerate()
            .map(|(t, mut row)| {
                row.sort_by_key(|&(_, count)| std::cmp::Reverse(count));
                row.into_iter()
                    .take(24)
                    .map(|(u, n)| {
                        (
                            u,
                            n as f64 / (docs[t].len() as f64 * docs[u].len() as f64).sqrt(),
                        )
                    })
                    .collect()
            })
            .collect();
        Self {
            names,
            ids,
            docs,
            edges,
            size,
        }
    }

    fn propagate(
        &self,
        q: &str,
        hits: &[u8],
        geometry: Vec<(String, f64, f64)>,
        enabled: bool,
    ) -> (Vec<u8>, Paths) {
        let mut bonus = vec![0f64; self.size];
        let mut seeds = Vec::new();
        let mut strength = vec![0f64; self.names.len()];
        for (t, name) in self.names.iter().enumerate() {
            if q.contains(name) {
                for &i in &self.docs[t] {
                    bonus[i] = 0.54;
                }
                strength[t] = 1.;
            } else if enabled
                && self.docs[t].iter().any(|&i| {
                    f64::from_ne_bytes(hits[i * 8..i * 8 + 8].try_into().unwrap()) >= 0.44
                })
            {
                strength[t] = 0.35;
            }
            if strength[t] > 0. {
                seeds.push(t);
            }
        }
        if !enabled {
            return (to_bytes(bonus), Paths::new());
        }
        for (name, cosine, distance) in geometry {
            if cosine < 0.62 {
                continue;
            }
            if let Some(&t) = self.ids.get(&name) {
                if strength[t] == 0. {
                    seeds.push(t);
                }
                strength[t] = strength[t].max(0.42 * (-distance / 3.).exp());
            }
        }
        seeds.sort_by(|a, b| strength[*b].total_cmp(&strength[*a]));
        seeds.truncate(32);
        // A hop reads only the previous frontier. Keep first arrival on ties.
        let mut paths: HashMap<usize, (f64, Vec<usize>)> = HashMap::new();
        for &t in &seeds {
            paths.insert(t, (strength[t], vec![t]));
        }
        let mut front = seeds;
        for _ in 0..2 {
            let mut next = vec![];
            let mut updates = HashMap::new();
            for t in front {
                let (s, path) = &paths[&t];
                for &(u, w) in &self.edges[t] {
                    let score = s * 0.68 * w;
                    if score < 0.04
                        || path.contains(&u)
                        || paths.get(&u).is_some_and(|(v, _)| score <= *v)
                        || updates.get(&u).is_some_and(|(v, _)| score <= *v)
                    {
                        continue;
                    }
                    let mut link = path.clone();
                    link.push(u);
                    if updates.insert(u, (score, link)).is_none() {
                        next.push(u);
                    }
                }
            }
            paths.extend(updates);
            front = next;
        }
        let mut out = Paths::new();
        for (t, (score, path)) in paths {
            for &i in &self.docs[t] {
                bonus[i] = bonus[i].max((0.42 * score).min(0.18));
            }
            out.insert(
                self.names[t].clone(),
                (score, path.iter().map(|&i| self.names[i].clone()).collect()),
            );
        }
        (to_bytes(bonus), out)
    }
}

#[pymethods]
impl TagGraph {
    #[new]
    fn new(py: Python<'_>, rows: Vec<Vec<String>>) -> Self {
        py.detach(move || Self::build(rows))
    }
    fn routes<'py>(
        &self,
        py: Python<'py>,
        q: String,
        hits: &[u8],
        geometry: Vec<(String, f64, f64)>,
        enabled: bool,
    ) -> PyResult<Output<'py>> {
        if hits.len() != self.size * 8 {
            return Err(PyValueError::new_err("Expected one float64 per note"));
        }
        let (bonus, paths) = py.detach(|| self.propagate(&q, hits, geometry, enabled));
        Ok((PyBytes::new(py, &bonus), paths))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn two_hop_limit() {
        let graph = TagGraph::build(vec![
            vec!["a".into(), "b".into()],
            vec!["b".into(), "c".into()],
            vec!["c".into(), "d".into()],
        ]);
        let (_, paths) = graph.propagate("a", &[0; 24], vec![], true);
        assert_eq!(paths["c"].1, ["a", "b", "c"]);
        assert!(!paths.contains_key("d"));
    }
}
