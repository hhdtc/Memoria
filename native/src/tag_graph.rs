//! Stable, bounded propagation over the tags of a filtered note snapshot.

use crate::buffers;
use pyo3::exceptions::PyValueError;
use pyo3::types::PyBytes;
use pyo3::{pyclass, pymethods, Bound, PyResult, Python};
use std::cmp::Reverse;
use std::collections::HashMap;
use std::mem;

const MAX_NEIGHBORS: usize = 24;
const MAX_SEEDS: usize = 32;
const MAX_HOPS: usize = 2;

#[derive(Clone, Copy, PartialEq, Eq)]
enum Propagation {
    DirectOnly,
    TwoHops,
}

struct NeighborCount {
    target: usize,
    occurrences: usize,
}

struct Edge {
    target: usize,
    weight: f64,
}

struct Route {
    score: f64,
    tags: Vec<usize>,
}

struct Matches {
    bonuses: Vec<f64>,
    routes: HashMap<usize, Route>,
}

/// Immutable tag associations built from one list of tag names per note.
#[pyclass(frozen)]
pub(super) struct TagGraph {
    names: Vec<String>,
    ids: HashMap<String, usize>,
    documents: Vec<Vec<usize>>,
    edges: Vec<Vec<Edge>>,
    note_count: usize,
}

impl TagGraph {
    fn build(rows: Vec<Vec<String>>) -> Self {
        let note_count = rows.len();
        let mut ids = HashMap::new();
        let mut names = Vec::new();
        let mut documents: Vec<Vec<usize>> = Vec::new();
        let mut counts: Vec<Vec<NeighborCount>> = Vec::new();
        let mut slots = HashMap::new();
        for (note, row) in rows.into_iter().enumerate() {
            let mut tags = Vec::with_capacity(row.len());
            for name in row {
                let tag = if let Some(&tag) = ids.get(&name) {
                    tag
                } else {
                    // Only distinct names need an owned copy for reverse lookup.
                    let tag = names.len();
                    ids.insert(name.clone(), tag);
                    names.push(name);
                    documents.push(Vec::new());
                    counts.push(Vec::new());
                    tag
                };
                documents[tag].push(note);
                tags.push(tag);
            }

            for &source in &tags {
                for &target in &tags {
                    if source == target {
                        continue;
                    }
                    let neighbors = &mut counts[source];
                    let slot = *slots.entry((source, target)).or_insert_with(|| {
                        neighbors.push(NeighborCount {
                            target,
                            occurrences: 0,
                        });
                        neighbors.len() - 1
                    });
                    neighbors[slot].occurrences += 1;
                }
            }
        }

        let mut edges = Vec::with_capacity(counts.len());
        for (source, mut neighbors) in counts.into_iter().enumerate() {
            // Stable on equal counts, matching Python Counter.most_common.
            neighbors.sort_by_key(|neighbor| Reverse(neighbor.occurrences));
            let mut outgoing = Vec::with_capacity(neighbors.len().min(MAX_NEIGHBORS));
            for neighbor in neighbors.into_iter().take(MAX_NEIGHBORS) {
                let scale =
                    documents[source].len() as f64 * documents[neighbor.target].len() as f64;
                outgoing.push(Edge {
                    target: neighbor.target,
                    weight: neighbor.occurrences as f64 / scale.sqrt(),
                });
            }
            edges.push(outgoing);
        }
        Self {
            names,
            ids,
            documents,
            edges,
            note_count,
        }
    }

    fn propagate(
        &self,
        query: &str,
        hits: &[u8],
        geometry: &[(String, f64, f64)],
        mode: Propagation,
    ) -> Matches {
        let mut bonuses = vec![0.0; self.note_count];
        let mut seeds = Vec::new();
        let mut strength = vec![0.0_f64; self.names.len()];
        for (tag, name) in self.names.iter().enumerate() {
            if query.contains(name) {
                for &note in &self.documents[tag] {
                    bonuses[note] = 0.54;
                }
                strength[tag] = 1.0;
            } else if mode == Propagation::TwoHops
                && self.documents[tag].iter().any(|&note| {
                    let offset = note * mem::size_of::<f64>();
                    let bytes = hits[offset..offset + mem::size_of::<f64>()]
                        .try_into()
                        .expect("routes validates one float64 per note");
                    f64::from_ne_bytes(bytes) >= 0.44
                })
            {
                strength[tag] = 0.35;
            }
            if strength[tag] > 0.0 {
                seeds.push(tag);
            }
        }
        if mode == Propagation::DirectOnly {
            return Matches {
                bonuses,
                routes: HashMap::new(),
            };
        }
        for (name, cosine, distance) in geometry {
            if *cosine < 0.62 {
                continue;
            }
            if let Some(&tag) = self.ids.get(name) {
                if strength[tag] == 0.0 {
                    seeds.push(tag);
                }
                strength[tag] = strength[tag].max(0.42 * (-distance / 3.0).exp());
            }
        }
        seeds.sort_by(|&left, &right| strength[right].total_cmp(&strength[left]));
        seeds.truncate(MAX_SEEDS);
        let routes = self.expand(seeds, &strength);
        for (&tag, route) in &routes {
            for &note in &self.documents[tag] {
                bonuses[note] = bonuses[note].max((0.42 * route.score).min(0.18));
            }
        }
        Matches { bonuses, routes }
    }

    fn expand(&self, seeds: Vec<usize>, strength: &[f64]) -> HashMap<usize, Route> {
        let mut routes = HashMap::new();
        for &tag in &seeds {
            routes.insert(
                tag,
                Route {
                    score: strength[tag],
                    tags: vec![tag],
                },
            );
        }
        let mut frontier = seeds;
        for _ in 0..MAX_HOPS {
            // Read only the previous frontier. Keep first arrival on ties.
            let mut next = Vec::new();
            let mut updates: HashMap<usize, Route> = HashMap::new();
            for source in frontier {
                let route = &routes[&source];
                for edge in &self.edges[source] {
                    let target = edge.target;
                    let score = route.score * 0.68 * edge.weight;
                    if score < 0.04
                        || route.tags.contains(&target)
                        || routes.get(&target).is_some_and(|old| score <= old.score)
                        || updates.get(&target).is_some_and(|old| score <= old.score)
                    {
                        continue;
                    }
                    let mut tags = Vec::with_capacity(route.tags.len() + 1);
                    tags.extend_from_slice(&route.tags);
                    tags.push(target);
                    if updates.insert(target, Route { score, tags }).is_none() {
                        next.push(target);
                    }
                }
            }
            routes.extend(updates);
            frontier = next;
        }
        routes
    }
}

// Python expects {tag: (strength, path)}. Borrow names until PyO3 converts them.
type Paths<'graph> = HashMap<&'graph str, (f64, Vec<&'graph str>)>;
type RouteOutput<'py, 'graph> = (Bound<'py, PyBytes>, Paths<'graph>);

#[pymethods]
impl TagGraph {
    #[new]
    fn new(py: Python<'_>, rows: Vec<Vec<String>>) -> Self {
        py.detach(move || Self::build(rows))
    }

    /// Return native float64 bonuses and strongest paths for (tag, cosine, distance) inputs.
    /// With propagation disabled, only literal tag matches receive bonuses.
    /// Raises `ValueError` unless `hits` contains one native float64 per note.
    fn routes<'py, 'graph>(
        &'graph self,
        py: Python<'py>,
        q: &str,
        hits: &[u8],
        geometry: Vec<(String, f64, f64)>,
        enabled: bool,
    ) -> PyResult<RouteOutput<'py, 'graph>> {
        if hits.len() != self.note_count * mem::size_of::<f64>() {
            return Err(PyValueError::new_err("Expected one float64 per note"));
        }
        let mode = if enabled {
            Propagation::TwoHops
        } else {
            Propagation::DirectOnly
        };
        let matches = py.detach(|| self.propagate(q, hits, &geometry, mode));
        let mut paths = Paths::with_capacity(matches.routes.len());
        for (tag, route) in matches.routes {
            let names = route
                .tags
                .iter()
                .map(|&id| self.names[id].as_str())
                .collect();
            paths.insert(self.names[tag].as_str(), (route.score, names));
        }
        Ok((buffers::scores(py, &matches.bonuses)?, paths))
    }
}

#[cfg(test)]
mod tests {
    use super::{Propagation, TagGraph};

    #[test]
    fn two_hop_limit() {
        let graph = TagGraph::build(vec![
            vec!["a".into(), "b".into()],
            vec!["b".into(), "c".into()],
            vec!["c".into(), "d".into()],
        ]);
        let matches = graph.propagate("a", &[0; 24], &[], Propagation::TwoHops);
        assert_eq!(
            matches.routes[&graph.ids["c"]].tags,
            [graph.ids["a"], graph.ids["b"], graph.ids["c"]]
        );
        assert!(
            !matches.routes.contains_key(&graph.ids["d"]),
            "three hops exceed the limit"
        );
    }

    #[test]
    fn equal_scores_keep_the_first_path() {
        let graph = TagGraph::build(vec![
            vec!["a".into(), "z".into()],
            vec!["a".into(), "b".into()],
            vec!["b".into(), "c".into()],
            vec!["z".into(), "c".into()],
        ]);
        let matches = graph.propagate("a", &[0; 32], &[], Propagation::TwoHops);
        let path = &matches.routes[&graph.ids["c"]].tags;
        assert_eq!(path, &[graph.ids["a"], graph.ids["z"], graph.ids["c"]]);
    }

    #[test]
    fn direct_matches_ignore_geometry_and_hit_scores() {
        let graph = TagGraph::build(vec![vec!["a".into()], vec!["b".into()]]);
        let geometry = [("b".into(), 0.9, 0.0)];
        let hits = [0.0_f64.to_ne_bytes(), 0.9_f64.to_ne_bytes()].concat();
        let matches = graph.propagate("a", &hits, &geometry, Propagation::DirectOnly);
        assert_eq!(matches.bonuses, [0.54, 0.0]);
        assert!(
            matches.routes.is_empty(),
            "direct matches must not seed paths"
        );
    }
}
