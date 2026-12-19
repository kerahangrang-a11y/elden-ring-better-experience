use std::{fs, path::Path};

use npc_spawner::catalog::Entry;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Scheme {
    A,
    B,
    C,
}

impl Scheme {
    pub fn from_index(index: usize) -> Self {
        match index % 3 {
            0 => Self::A,
            1 => Self::B,
            _ => Self::C,
        }
    }

    pub fn index(self) -> usize {
        match self {
            Self::A => 0,
            Self::B => 1,
            Self::C => 2,
        }
    }

    pub fn label(self) -> &'static str {
        match self {
            Self::A => "A",
            Self::B => "B",
            Self::C => "C",
        }
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct PlanSlotSpec {
    pub npc_id: u32,
    /// A = 1, B = 2, C = 4.
    pub weight: u32,
    pub corrupt: bool,
    pub cameo_slot: bool,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct PriorityPlan {
    pub key: String,
    pub boss_keywords: Vec<String>,
    pub cameo_id: Option<u32>,
    pub cameo_quote: Option<String>,
    pub schemes: [Vec<PlanSlotSpec>; 3],
}

impl PriorityPlan {
    pub fn matches_entry(&self, entry: &Entry) -> bool {
        let haystack = format!("{} {}", entry.name, entry.english).to_ascii_lowercase();
        self.boss_keywords
            .iter()
            .any(|keyword| haystack.contains(&keyword.to_ascii_lowercase()))
    }

    #[cfg(test)]
    pub fn matches_name(&self, name: &str, english: &str) -> bool {
        let haystack = format!("{name} {english}").to_ascii_lowercase();
        self.boss_keywords
            .iter()
            .any(|keyword| haystack.contains(&keyword.to_ascii_lowercase()))
    }
}

#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct PriorityPlanBook {
    plans: Vec<PriorityPlan>,
}

impl PriorityPlanBook {
    pub fn load(path: &Path) -> Self {
        fs::read_to_string(path)
            .map(|text| Self::parse(&text))
            .unwrap_or_default()
    }

    pub fn parse(text: &str) -> Self {
        let mut plans = Vec::new();
        let mut current: Option<PlanBuilder> = None;
        for raw in text.lines() {
            let line = raw.split([';', '#']).next().unwrap_or_default().trim();
            if line.is_empty() {
                continue;
            }
            if line.starts_with('[') && line.ends_with(']') {
                if let Some(builder) = current.take() {
                    if let Some(plan) = builder.finish() {
                        plans.push(plan);
                    }
                }
                let section = line[1..line.len() - 1].trim();
                current = section
                    .strip_prefix("PriorityPlan.")
                    .filter(|key| !key.trim().is_empty())
                    .map(|key| PlanBuilder::new(key.trim()));
                continue;
            }
            let Some((key, value)) = line.split_once('=') else {
                continue;
            };
            let Some(builder) = current.as_mut() else {
                continue;
            };
            builder.apply(key.trim(), value.trim());
        }
        if let Some(builder) = current {
            if let Some(plan) = builder.finish() {
                plans.push(plan);
            }
        }
        Self { plans }
    }

    #[cfg(test)]
    pub fn plans(&self) -> &[PriorityPlan] {
        &self.plans
    }

    pub fn find_for_entry(&self, entry: &Entry) -> Option<&PriorityPlan> {
        self.plans.iter().find(|plan| plan.matches_entry(entry))
    }
}

#[derive(Clone, Debug)]
struct PlanBuilder {
    key: String,
    boss_keywords: Vec<String>,
    cameo_id: Option<u32>,
    cameo_quote: Option<String>,
    scheme_specs: [Vec<PlanSlotSpec>; 3],
}

impl PlanBuilder {
    fn new(key: &str) -> Self {
        Self {
            key: key.to_string(),
            boss_keywords: Vec::new(),
            cameo_id: None,
            cameo_quote: None,
            scheme_specs: [Vec::new(), Vec::new(), Vec::new()],
        }
    }

    fn apply(&mut self, key: &str, value: &str) {
        match key.to_ascii_lowercase().as_str() {
            "bossname" | "bossnames" => {
                self.boss_keywords = value
                    .split([',', '|'])
                    .map(str::trim)
                    .filter(|item| !item.is_empty())
                    .map(str::to_string)
                    .collect();
            }
            "cameoid" => {
                self.cameo_id = value
                    .split_whitespace()
                    .next()
                    .and_then(|first| first.parse::<u32>().ok());
            }
            "cameoquote" => {
                self.cameo_quote = (!value.trim().is_empty()).then(|| value.trim().to_string());
            }
            "schemea" => self.scheme_specs[0] = parse_slots(value),
            "schemeb" => self.scheme_specs[1] = parse_slots(value),
            "schemec" => self.scheme_specs[2] = parse_slots(value),
            _ => {}
        }
    }

    fn finish(self) -> Option<PriorityPlan> {
        if self.boss_keywords.is_empty() || self.scheme_specs.iter().any(|scheme| scheme.is_empty())
        {
            return None;
        }
        Some(PriorityPlan {
            key: self.key,
            boss_keywords: self.boss_keywords,
            cameo_id: self.cameo_id,
            cameo_quote: self.cameo_quote,
            schemes: self.scheme_specs,
        })
    }
}

fn parse_slots(value: &str) -> Vec<PlanSlotSpec> {
    value
        .split(',')
        .filter_map(|raw| {
            let mut parts = raw.trim().split(':').map(str::trim);
            let weight_text = parts.next()?.to_ascii_uppercase();
            let weight = match weight_text.as_str() {
                "A" | "1" => 1,
                "B" | "2" => 2,
                "C" | "4" => 4,
                _ => return None,
            };
            let npc_id = parts.next()?.parse::<u32>().ok()?;
            let mut corrupt = false;
            let mut cameo_slot = false;
            for flag in parts {
                match flag.to_ascii_lowercase().as_str() {
                    "corrupt" | "disorder" | "腐败" => corrupt = true,
                    "cameo" | "rare" => cameo_slot = true,
                    _ => {}
                }
            }
            Some(PlanSlotSpec {
                npc_id,
                weight,
                corrupt,
                cameo_slot,
            })
        })
        .take(12)
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_three_priority_schemes_and_flags() {
        let book = PriorityPlanBook::parse(
            "[PriorityPlan.Radahn]\n\
             BossName=Starscourge Radahn, 拉塔恩\n\
             CameoId=30106000\n\
             SchemeA=A:30000000, A:30000100, B:30100000:cameo:corrupt\n\
             SchemeB=A:30000200, A:30000300, B:30100100:cameo:corrupt\n\
             SchemeC=A:30000600, A:30001000, B:30100200:cameo:corrupt\n\
             [Other]\n\
             SchemeA=A:1\n",
        );
        assert_eq!(book.plans().len(), 1);
        let plan = &book.plans()[0];
        assert_eq!(plan.key, "Radahn");
        assert_eq!(plan.cameo_id, Some(30106000));
        assert_eq!(
            [
                plan.schemes[0].len(),
                plan.schemes[1].len(),
                plan.schemes[2].len()
            ],
            [3usize, 3usize, 3usize]
        );
        assert_eq!(plan.schemes[0][0].weight, 1);
        assert_eq!(plan.schemes[0][2].weight, 2);
        assert!(plan.schemes[0][2].corrupt);
        assert!(plan.schemes[0][2].cameo_slot);
        assert!(plan.matches_name("星蚀拉塔恩", "Starscourge Radahn"));
    }

    #[test]
    fn rejects_schemes_with_missing_or_invalid_sections() {
        let book = PriorityPlanBook::parse(
            "[PriorityPlan.Broken]\n\
             BossName=Malenia\n\
             SchemeA=A:38000000\n\
             SchemeB=Z:38000000\n\
             SchemeC=A:38001000\n",
        );
        assert!(book.plans().is_empty());
        assert_eq!(Scheme::from_index(7), Scheme::B);
    }

    #[test]
    fn shipped_ini_contains_malenia_and_radahn_three_scheme_scripts() {
        let book = PriorityPlanBook::parse(include_str!(
            "../BetterExperience.BossReinforcements.Plans.ini"
        ));
        assert_eq!(book.plans().len(), 2);
        let malenia = book
            .plans()
            .iter()
            .find(|plan| plan.key == "Malenia")
            .unwrap();
        assert_eq!(malenia.cameo_id, Some(30500140));
        assert!(
            malenia
                .boss_keywords
                .iter()
                .any(|name| name.contains("女武神"))
        );
        assert!(malenia.schemes.iter().all(|scheme| scheme.len() == 3));

        let radahn = book
            .plans()
            .iter()
            .find(|plan| plan.key == "Radahn")
            .unwrap();
        assert_eq!(radahn.cameo_id, Some(30106051));
        assert!(
            radahn
                .schemes
                .iter()
                .all(|scheme| scheme.iter().filter(|slot| slot.corrupt).count() == 1)
        );
    }
}
