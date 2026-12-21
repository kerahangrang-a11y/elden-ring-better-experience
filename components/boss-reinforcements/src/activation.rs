use std::{
    fs,
    io::ErrorKind,
    path::{Path, PathBuf},
};

pub(crate) const CORE_ACTIVATION_ID: &str = "better-exp-boss-reinforcements";
pub(crate) const PRIORITY_PLANS_ACTIVATION_ID: &str = "better-exp-boss-priority-plans";
pub(crate) const ATTRACTION_ACTIVATION_ID: &str = "better-exp-spirit-ash-attraction";

const SNAPSHOT_KIND: &str = "plugin-activation-snapshot";
const SNAPSHOT_VERSION: i64 = 2;
const MAX_JSON_DEPTH: usize = 64;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum Gate {
    Legacy,
    Active,
    Inactive,
}

#[derive(Debug, PartialEq, Eq)]
pub(crate) enum SnapshotState {
    Missing,
    Valid(Snapshot),
    Invalid(String),
}

#[derive(Debug, PartialEq, Eq)]
pub(crate) struct Snapshot {
    modules: Vec<ModuleState>,
}

#[derive(Debug, PartialEq, Eq)]
struct ModuleState {
    activation_id: String,
    activation_kind: String,
    active: bool,
    requires_core: Option<String>,
}

impl SnapshotState {
    pub(crate) fn gate(&self, activation_id: &str) -> Gate {
        match self {
            Self::Missing => Gate::Legacy,
            Self::Invalid(_) => Gate::Inactive,
            Self::Valid(snapshot) => {
                if snapshot.allows(activation_id) {
                    Gate::Active
                } else {
                    Gate::Inactive
                }
            }
        }
    }

    pub(crate) fn allows(&self, activation_id: &str) -> bool {
        self.gate(activation_id) != Gate::Inactive
    }
}

impl Snapshot {
    fn allows(&self, activation_id: &str) -> bool {
        let Some(module) = self
            .modules
            .iter()
            .find(|module| module.activation_id == activation_id)
        else {
            return false;
        };
        if !module.active {
            return false;
        }
        let Some(core_id) = module.requires_core.as_deref() else {
            return true;
        };
        self.modules.iter().any(|core| {
            core.activation_kind == "core" && core.activation_id == core_id && core.active
        })
    }
    fn validate(&self) -> Result<(), String> {
        let mut ids = std::collections::HashSet::with_capacity(self.modules.len());
        for module in &self.modules {
            if module.activation_id.is_empty() {
                return Err("activation_modules 包含空 activation_id".into());
            }
            if !ids.insert(module.activation_id.as_str()) {
                return Err(format!(
                    "activation_modules 重复声明 {}",
                    module.activation_id
                ));
            }
            if !matches!(module.activation_kind.as_str(), "core" | "module") {
                return Err(format!(
                    "activation_modules 的 {} 使用了无效 activation_kind",
                    module.activation_id
                ));
            }
        }
        Ok(())
    }
}

pub(crate) fn snapshot_path(runtime_dir: &Path) -> Option<PathBuf> {
    runtime_dir
        .parent()
        .map(|mod_root| mod_root.join("plugins").join("activation.json"))
}

pub(crate) fn load(runtime_dir: &Path) -> SnapshotState {
    let Some(path) = snapshot_path(runtime_dir) else {
        return SnapshotState::Invalid("DLL 目录没有可解析的上级 mod 目录".into());
    };
    let text = match fs::read_to_string(&path) {
        Ok(text) => text,
        Err(error) if error.kind() == ErrorKind::NotFound => return SnapshotState::Missing,
        Err(error) => {
            return SnapshotState::Invalid(format!("无法读取 {}: {error}", path.display()));
        }
    };
    match parse_snapshot(&text) {
        Ok(snapshot) => SnapshotState::Valid(snapshot),
        Err(error) => SnapshotState::Invalid(format!("{}: {error}", path.display())),
    }
}

fn parse_snapshot(text: &str) -> Result<Snapshot, String> {
    let mut parser = JsonParser::new(text);
    parser.skip_whitespace();
    parser.expect_char('{')?;
    parser.skip_whitespace();

    let mut kind = None;
    let mut version = None;
    let mut modules = None;
    let mut first = true;
    while !parser.peek_is('}') {
        if !first {
            parser.expect_char(',')?;
            parser.skip_whitespace();
        }
        first = false;
        let key = parser.parse_string()?;
        parser.skip_whitespace();
        parser.expect_char(':')?;
        parser.skip_whitespace();
        match key.as_str() {
            "kind" => {
                if kind.is_some() {
                    return Err("顶层 kind 重复".into());
                }
                kind = Some(parser.parse_string()?);
            }
            "schema_version" => {
                if version.is_some() {
                    return Err("顶层 schema_version 重复".into());
                }
                version = Some(parser.parse_integer()?);
            }
            "activation_modules" => {
                if modules.is_some() {
                    return Err("顶层 activation_modules 重复".into());
                }
                modules = Some(parser.parse_modules()?);
            }
            _ => parser.skip_value(1)?,
        }
        parser.skip_whitespace();
    }
    parser.expect_char('}')?;
    parser.skip_whitespace();
    if !parser.is_eof() {
        return Err("顶层 JSON 之后存在多余内容".into());
    }

    if kind.as_deref() != Some(SNAPSHOT_KIND) {
        return Err("kind 不是 plugin-activation-snapshot".into());
    }
    if version != Some(SNAPSHOT_VERSION) {
        return Err("schema_version 不是 2".into());
    }
    let modules = modules.ok_or_else(|| "缺少 activation_modules".to_string())?;
    let snapshot = Snapshot { modules };
    snapshot.validate()?;
    Ok(snapshot)
}

struct JsonParser<'a> {
    input: &'a str,
    index: usize,
}

impl<'a> JsonParser<'a> {
    fn new(input: &'a str) -> Self {
        Self { input, index: 0 }
    }

    fn is_eof(&self) -> bool {
        self.index == self.input.len()
    }

    fn peek(&self) -> Option<char> {
        self.input[self.index..].chars().next()
    }

    fn peek_is(&self, expected: char) -> bool {
        self.peek() == Some(expected)
    }

    fn next_char(&mut self) -> Option<char> {
        let ch = self.peek()?;
        self.index += ch.len_utf8();
        Some(ch)
    }

    fn skip_whitespace(&mut self) {
        while self
            .peek()
            .is_some_and(|ch| matches!(ch, ' ' | '\n' | '\r' | '\t'))
        {
            self.index += 1;
        }
    }

    fn expect_char(&mut self, expected: char) -> Result<(), String> {
        match self.next_char() {
            Some(actual) if actual == expected => Ok(()),
            Some(actual) => Err(format!("期望 {expected:?}，实际为 {actual:?}")),
            None => Err(format!("意外结束，期望 {expected:?}")),
        }
    }

    fn parse_string(&mut self) -> Result<String, String> {
        self.expect_char('"')?;
        let mut output = String::new();
        loop {
            let ch = self.next_char().ok_or_else(|| "字符串未闭合".to_string())?;
            match ch {
                '"' => return Ok(output),
                '\\' => {
                    let escaped = self
                        .next_char()
                        .ok_or_else(|| "字符串转义未完成".to_string())?;
                    match escaped {
                        '"' | '\\' | '/' => output.push(escaped),
                        'b' => output.push('\u{0008}'),
                        'f' => output.push('\u{000c}'),
                        'n' => output.push('\n'),
                        'r' => output.push('\r'),
                        't' => output.push('\t'),
                        'u' => {
                            let high = self.parse_hex_quad()?;
                            let scalar = if (0xd800..=0xdbff).contains(&high) {
                                self.expect_char('\\')?;
                                self.expect_char('u')?;
                                let low = self.parse_hex_quad()?;
                                if !(0xdc00..=0xdfff).contains(&low) {
                                    return Err("JSON 字符串包含无效的代理对".into());
                                }
                                0x10000 + (((high as u32) - 0xd800) << 10) + ((low as u32) - 0xdc00)
                            } else if (0xdc00..=0xdfff).contains(&high) {
                                return Err("JSON 字符串包含孤立的低代理项".into());
                            } else {
                                high as u32
                            };
                            output.push(
                                char::from_u32(scalar)
                                    .ok_or_else(|| "JSON 字符串包含无效 Unicode".to_string())?,
                            );
                        }
                        _ => return Err(format!("无效 JSON 转义 \\{escaped}")),
                    }
                }
                ch if ch < '\u{20}' => {
                    return Err(format!("JSON 字符串包含未转义控制字符 U+{:04X}", ch as u32));
                }
                ch => output.push(ch),
            }
        }
    }

    fn parse_hex_quad(&mut self) -> Result<u16, String> {
        let mut value = 0u16;
        for _ in 0..4 {
            let ch = self
                .next_char()
                .ok_or_else(|| "Unicode 转义未完成".to_string())?;
            let digit = ch
                .to_digit(16)
                .ok_or_else(|| format!("无效十六进制字符 {ch:?}"))?;
            value = (value << 4) | digit as u16;
        }
        Ok(value)
    }

    fn parse_integer(&mut self) -> Result<i64, String> {
        let start = self.index;
        if self.peek_is('-') {
            self.index += 1;
        }
        match self.peek() {
            Some('0') => self.index += 1,
            Some('1'..='9') => {
                while self.peek().is_some_and(|ch| ch.is_ascii_digit()) {
                    self.index += 1;
                }
            }
            _ => return Err("schema_version 必须是整数".into()),
        }
        if self.peek().is_some_and(|ch| matches!(ch, '.' | 'e' | 'E')) {
            return Err("schema_version 必须是整数".into());
        }
        self.input[start..self.index]
            .parse::<i64>()
            .map_err(|_| "schema_version 超出整数范围".into())
    }

    fn parse_modules(&mut self) -> Result<Vec<ModuleState>, String> {
        self.expect_char('[')?;
        self.skip_whitespace();
        let mut modules = Vec::new();
        if self.peek_is(']') {
            self.index += 1;
            return Ok(modules);
        }
        loop {
            modules.push(self.parse_module()?);
            self.skip_whitespace();
            match self.next_char() {
                Some(',') => {
                    self.skip_whitespace();
                }
                Some(']') => return Ok(modules),
                Some(actual) => {
                    return Err(format!(
                        "activation_modules 期望 ',' 或 ']'，实际为 {actual:?}"
                    ));
                }
                None => return Err("activation_modules 未闭合".into()),
            }
        }
    }

    fn parse_module(&mut self) -> Result<ModuleState, String> {
        self.skip_whitespace();
        self.expect_char('{')?;
        self.skip_whitespace();

        let mut activation_id = None;
        let mut activation_kind = None;
        let mut active = None;
        let mut requires_core = None;
        let mut has_requires_core = false;
        let mut first = true;
        while !self.peek_is('}') {
            if !first {
                self.expect_char(',')?;
                self.skip_whitespace();
            }
            first = false;
            let key = self.parse_string()?;
            self.skip_whitespace();
            self.expect_char(':')?;
            self.skip_whitespace();
            match key.as_str() {
                "activation_id" => {
                    if activation_id.is_some() {
                        return Err("activation_modules 条目重复 activation_id".into());
                    }
                    activation_id = Some(self.parse_string()?);
                }
                "activation_kind" => {
                    if activation_kind.is_some() {
                        return Err("activation_modules 条目重复 activation_kind".into());
                    }
                    activation_kind = Some(self.parse_string()?);
                }
                "active" => {
                    if active.is_some() {
                        return Err("activation_modules 条目重复 active".into());
                    }
                    active = Some(self.parse_bool()?);
                }
                "requires_core" => {
                    if has_requires_core {
                        return Err("activation_modules 条目重复 requires_core".into());
                    }
                    has_requires_core = true;
                    requires_core = self.parse_nullable_string()?;
                }
                _ => self.skip_value(1)?,
            }
            self.skip_whitespace();
        }
        self.expect_char('}')?;
        Ok(ModuleState {
            activation_id: activation_id
                .ok_or_else(|| "activation_modules 条目缺少 activation_id".to_string())?,
            activation_kind: activation_kind
                .ok_or_else(|| "activation_modules 条目缺少 activation_kind".to_string())?,
            active: active.ok_or_else(|| "activation_modules 条目缺少 active".to_string())?,
            requires_core,
        })
    }

    fn parse_bool(&mut self) -> Result<bool, String> {
        if self.input[self.index..].starts_with("true") {
            self.index += 4;
            Ok(true)
        } else if self.input[self.index..].starts_with("false") {
            self.index += 5;
            Ok(false)
        } else {
            Err("active 必须是布尔值".into())
        }
    }

    fn parse_nullable_string(&mut self) -> Result<Option<String>, String> {
        if self.input[self.index..].starts_with("null") {
            self.index += 4;
            Ok(None)
        } else {
            self.parse_string().map(Some)
        }
    }

    fn skip_value(&mut self, depth: usize) -> Result<(), String> {
        if depth > MAX_JSON_DEPTH {
            return Err("JSON 嵌套超过安全深度".into());
        }
        match self.peek() {
            Some('"') => {
                self.parse_string()?;
            }
            Some('{') => self.skip_object(depth)?,
            Some('[') => self.skip_array(depth)?,
            Some('t') if self.input[self.index..].starts_with("true") => self.index += 4,
            Some('f') if self.input[self.index..].starts_with("false") => self.index += 5,
            Some('n') if self.input[self.index..].starts_with("null") => self.index += 4,
            Some('-' | '0'..='9') => self.skip_number()?,
            Some(actual) => return Err(format!("无效 JSON 值起始字符 {actual:?}")),
            None => return Err("JSON 值意外结束".into()),
        }
        Ok(())
    }

    fn skip_object(&mut self, depth: usize) -> Result<(), String> {
        self.expect_char('{')?;
        self.skip_whitespace();
        if self.peek_is('}') {
            self.index += 1;
            return Ok(());
        }
        loop {
            self.parse_string()?;
            self.skip_whitespace();
            self.expect_char(':')?;
            self.skip_whitespace();
            self.skip_value(depth + 1)?;
            self.skip_whitespace();
            match self.next_char() {
                Some(',') => {
                    self.skip_whitespace();
                }
                Some('}') => return Ok(()),
                Some(actual) => {
                    return Err(format!("JSON 对象期望 ',' 或 '}}'，实际为 {actual:?}"));
                }
                None => return Err("JSON 对象未闭合".into()),
            }
        }
    }

    fn skip_array(&mut self, depth: usize) -> Result<(), String> {
        self.expect_char('[')?;
        self.skip_whitespace();
        if self.peek_is(']') {
            self.index += 1;
            return Ok(());
        }
        loop {
            self.skip_value(depth + 1)?;
            self.skip_whitespace();
            match self.next_char() {
                Some(',') => {
                    self.skip_whitespace();
                }
                Some(']') => return Ok(()),
                Some(actual) => {
                    return Err(format!("JSON 数组期望 ',' 或 ']'，实际为 {actual:?}"));
                }
                None => return Err("JSON 数组未闭合".into()),
            }
        }
    }

    fn skip_number(&mut self) -> Result<(), String> {
        if self.peek_is('-') {
            self.index += 1;
        }
        match self.peek() {
            Some('0') => self.index += 1,
            Some('1'..='9') => {
                while self.peek().is_some_and(|ch| ch.is_ascii_digit()) {
                    self.index += 1;
                }
            }
            _ => return Err("JSON 数字格式无效".into()),
        }
        if self.peek_is('.') {
            self.index += 1;
            let start = self.index;
            while self.peek().is_some_and(|ch| ch.is_ascii_digit()) {
                self.index += 1;
            }
            if self.index == start {
                return Err("JSON 数字小数部分为空".into());
            }
        }
        if self.peek().is_some_and(|ch| matches!(ch, 'e' | 'E')) {
            self.index += 1;
            if self.peek().is_some_and(|ch| matches!(ch, '+' | '-')) {
                self.index += 1;
            }
            let start = self.index;
            while self.peek().is_some_and(|ch| ch.is_ascii_digit()) {
                self.index += 1;
            }
            if self.index == start {
                return Err("JSON 数字指数部分为空".into());
            }
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::time::{SystemTime, UNIX_EPOCH};

    const VALID: &str = r#"{
        "kind": "plugin-activation-snapshot",
        "schema_version": 2,
        "plugins": [{"name": "兼容中文", "nested": {"enabled": true}}],
        "activation_modules": [
            {
                "activation_kind": "core",
                "activation_id": "better-exp-boss-reinforcements",
                "active": true,
                "requires_core": null
            },
            {
                "activation_kind": "module",
                "activation_id": "better-exp-spirit-ash-attraction",
                "active": true,
                "requires_core": "better-exp-boss-reinforcements"
            },
            {
                "activation_kind": "module",
                "activation_id": "better-exp-boss-priority-plans",
                "active": false,
                "requires_core": "better-exp-boss-reinforcements"
            }
        ]
    }"#;

    #[test]
    fn parses_valid_snapshot_and_resolves_module_gates() {
        let snapshot = parse_snapshot(VALID).unwrap();
        let state = SnapshotState::Valid(snapshot);
        assert_eq!(state.gate(CORE_ACTIVATION_ID), Gate::Active);
        assert_eq!(state.gate(ATTRACTION_ACTIVATION_ID), Gate::Active);
        assert_eq!(state.gate(PRIORITY_PLANS_ACTIVATION_ID), Gate::Inactive);
        assert_eq!(state.gate("missing-plugin"), Gate::Inactive);
    }

    #[test]
    fn disabled_core_blocks_dependent_modules() {
        let snapshot =
            parse_snapshot(&VALID.replace("\"active\": true", "\"active\": false")).unwrap();
        let state = SnapshotState::Valid(snapshot);
        assert_eq!(state.gate(CORE_ACTIVATION_ID), Gate::Inactive);
        assert_eq!(state.gate(ATTRACTION_ACTIVATION_ID), Gate::Inactive);
    }

    #[test]
    fn missing_snapshot_preserves_legacy_behavior() {
        assert_eq!(
            SnapshotState::Missing.gate(CORE_ACTIVATION_ID),
            Gate::Legacy
        );
        assert!(SnapshotState::Missing.allows(ATTRACTION_ACTIVATION_ID));
    }

    #[test]
    fn invalid_or_wrong_version_snapshot_fails_closed() {
        let wrong_kind = VALID.replace("plugin-activation-snapshot", "something-else");
        let wrong_version = VALID.replace("\"schema_version\": 2", "\"schema_version\": 1");
        let malformed = VALID.replace("\"active\": true", "\"active\": \"yes\"");
        for document in [wrong_kind, wrong_version, malformed] {
            assert!(parse_snapshot(&document).is_err());
            assert_eq!(
                SnapshotState::Invalid("test".into()).gate(CORE_ACTIVATION_ID),
                Gate::Inactive
            );
        }
    }

    #[test]
    fn rejects_duplicate_modules_and_trailing_content() {
        let duplicate = VALID.replace(
            "\"activation_id\": \"better-exp-boss-priority-plans\"",
            "\"activation_id\": \"better-exp-spirit-ash-attraction\"",
        );
        assert!(parse_snapshot(&duplicate).is_err());
        assert!(parse_snapshot(&format!("{VALID} null")).is_err());
    }

    #[test]
    fn loads_snapshot_from_mod_plugins_directory() {
        let suffix = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap()
            .as_nanos();
        let root = std::env::temp_dir().join(format!(
            "better-exp-activation-{}-{suffix}",
            std::process::id()
        ));
        let runtime = root.join("dll");
        let plugins = root.join("plugins");
        fs::create_dir_all(&runtime).unwrap();
        fs::create_dir_all(&plugins).unwrap();
        assert_eq!(load(&runtime), SnapshotState::Missing);
        fs::write(plugins.join("activation.json"), VALID).unwrap();
        let state = load(&runtime);
        assert_eq!(state.gate(CORE_ACTIVATION_ID), Gate::Active);
        let _ = fs::remove_dir_all(root);
    }
}
