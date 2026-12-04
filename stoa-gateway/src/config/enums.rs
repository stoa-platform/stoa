//! Typed enums for Config fields that were previously `String` with
//! documented-but-unenforced value sets (CAB-2165 Bundle 1 / P2-9 GW-2).
//!
//! Each enum uses `#[serde(rename_all = "snake_case")]` (or `kebab-case`
//! where the documented value contains a hyphen) so the serialized form is
//! identical to the strings previously accepted in YAML / env vars. No
//! implicit aliases — strict parsing rejects unknown values with a clear
//! "unknown variant" error at `Config::load()` time, instead of silently
//! falling through to a default.
//!
//! One explicit alias is kept: `co-pilot → Copilot` on
//! [`SupervisionDefaultTier`] for parity with
//! `supervision::SupervisionTier::from_header`.

use serde::{de, Deserialize, Serialize};
use std::fmt;

/// Git provider selector for UAC sync.
///
/// Env: `STOA_GIT_PROVIDER` (canonical values: `gitlab` | `github`).
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize, Default)]
#[serde(rename_all = "snake_case")]
pub enum GitProvider {
    #[default]
    Gitlab,
    Github,
}

impl GitProvider {
    /// Canonical lowercase string form (matches the serde `rename_all` output).
    pub fn as_str(self) -> &'static str {
        match self {
            Self::Gitlab => "gitlab",
            Self::Github => "github",
        }
    }
}

impl fmt::Display for GitProvider {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(self.as_str())
    }
}

/// Fallback tracing verbosity level set by `STOA_LOG_LEVEL` (default: `info`).
/// Accepts the five literal level names case-insensitively.
/// A valid `RUST_LOG` filter takes precedence.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Default)]
#[serde(rename_all = "snake_case")]
pub enum LogLevel {
    Trace,
    Debug,
    #[default]
    Info,
    Warn,
    Error,
}

impl LogLevel {
    /// Canonical lowercase string form (matches the serde `rename_all` output).
    pub fn as_str(self) -> &'static str {
        match self {
            Self::Trace => "trace",
            Self::Debug => "debug",
            Self::Info => "info",
            Self::Warn => "warn",
            Self::Error => "error",
        }
    }

    /// Filter directive used when `RUST_LOG` does not provide a valid filter.
    pub fn fallback_directive(level: Option<Self>) -> &'static str {
        level.unwrap_or_default().as_str()
    }
}

impl<'de> Deserialize<'de> for LogLevel {
    fn deserialize<D>(deserializer: D) -> Result<Self, D::Error>
    where
        D: serde::Deserializer<'de>,
    {
        struct LogLevelVisitor;

        impl de::Visitor<'_> for LogLevelVisitor {
            type Value = LogLevel;

            fn expecting(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
                f.write_str("one of `trace`, `debug`, `info`, `warn`, or `error`")
            }

            fn visit_str<E: de::Error>(self, value: &str) -> Result<LogLevel, E> {
                match value.to_ascii_lowercase().as_str() {
                    "trace" => Ok(LogLevel::Trace),
                    "debug" => Ok(LogLevel::Debug),
                    "info" => Ok(LogLevel::Info),
                    "warn" => Ok(LogLevel::Warn),
                    "error" => Ok(LogLevel::Error),
                    _ => Err(E::unknown_variant(
                        value,
                        &["trace", "debug", "info", "warn", "error"],
                    )),
                }
            }
        }

        deserializer.deserialize_str(LogLevelVisitor)
    }
}

impl fmt::Display for LogLevel {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(self.as_str())
    }
}

/// Log output format.
///
/// Informational only: the formatter is selected in `main.rs` based on
/// `RUST_LOG` / build flags. Env: `STOA_LOG_FORMAT`.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize, Default)]
#[serde(rename_all = "snake_case")]
pub enum LogFormat {
    #[default]
    Json,
    Pretty,
    Compact,
}

/// Deployment environment label for registration + observability.
///
/// Env: `STOA_ENVIRONMENT` (canonical values: `dev` | `staging` | `prod`).
/// Custom `Deserialize` accepts only literal strings so numeric enum variant
/// indexes (e.g. `0`) are rejected instead of mapping to `Dev`.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Default)]
#[serde(rename_all = "snake_case")]
pub enum Environment {
    #[default]
    Dev,
    Staging,
    Prod,
}

impl Environment {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::Dev => "dev",
            Self::Staging => "staging",
            Self::Prod => "prod",
        }
    }

    pub fn parse_literal(value: &str) -> Option<Self> {
        match value {
            "dev" => Some(Self::Dev),
            "staging" => Some(Self::Staging),
            "prod" => Some(Self::Prod),
            _ => None,
        }
    }
}

impl<'de> Deserialize<'de> for Environment {
    fn deserialize<D>(deserializer: D) -> Result<Self, D::Error>
    where
        D: serde::Deserializer<'de>,
    {
        struct EnvironmentVisitor;

        impl serde::de::Visitor<'_> for EnvironmentVisitor {
            type Value = Environment;

            fn expecting(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
                f.write_str("one of `dev`, `staging`, or `prod`")
            }

            fn visit_str<E>(self, value: &str) -> Result<Self::Value, E>
            where
                E: serde::de::Error,
            {
                Environment::parse_literal(value).ok_or_else(|| {
                    serde::de::Error::unknown_variant(value, &["dev", "staging", "prod"])
                })
            }
        }

        deserializer.deserialize_str(EnvironmentVisitor)
    }
}

impl fmt::Display for Environment {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(self.as_str())
    }
}

/// Shadow-mode traffic capture source (ADR-024 §5).
///
/// Env: `STOA_SHADOW_CAPTURE_SOURCE` (kebab-case values: `inline` |
/// `envoy-tap` | `port-mirror` | `kafka`).
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "kebab-case")]
pub enum ShadowCaptureSource {
    Inline,
    EnvoyTap,
    PortMirror,
    Kafka,
}

/// Default supervision tier when the `X-Hegemon-Supervision` header is absent
/// (CAB-1636).
///
/// Env: `STOA_SUPERVISION_DEFAULT_TIER` (canonical: `autopilot` | `copilot` |
/// `command`). Accepts `co-pilot` as a deprecated alias for parity with
/// `supervision::SupervisionTier::from_header`.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize, Default)]
#[serde(rename_all = "snake_case")]
pub enum SupervisionDefaultTier {
    #[default]
    Autopilot,
    #[serde(alias = "co-pilot")]
    Copilot,
    Command,
}

impl SupervisionDefaultTier {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::Autopilot => "autopilot",
            Self::Copilot => "copilot",
            Self::Command => "command",
        }
    }
}

impl fmt::Display for SupervisionDefaultTier {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(self.as_str())
    }
}

/// LLM proxy upstream provider format (CAB-1568).
///
/// Env: `STOA_LLM_PROXY_PROVIDER` (canonical: `anthropic` | `mistral` |
/// `openai`).
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum LlmProxyProvider {
    Anthropic,
    Mistral,
    Openai,
}

#[cfg(test)]
mod tests {
    use super::*;

    const LOG_LEVELS: [LogLevel; 5] = [
        LogLevel::Trace,
        LogLevel::Debug,
        LogLevel::Info,
        LogLevel::Warn,
        LogLevel::Error,
    ];

    #[test]
    fn git_provider_parses_canonical_values() {
        assert_eq!(
            serde_json::from_str::<GitProvider>("\"gitlab\"").unwrap(),
            GitProvider::Gitlab
        );
        assert_eq!(
            serde_json::from_str::<GitProvider>("\"github\"").unwrap(),
            GitProvider::Github
        );
    }

    #[test]
    fn regression_cab_2165_git_provider_rejects_unknown_value() {
        // Regression for CAB-2165 Bundle 1 / P2-9 GW-2.
        // Replaces the legacy test_git_provider_unknown_value_treated_as_gitlab
        // anti-pattern: strict parsing now surfaces typos instead of silently
        // falling through to the default.
        let err = serde_json::from_str::<GitProvider>("\"bitbucket\"")
            .expect_err("unknown variant should not deserialize");
        let msg = err.to_string();
        assert!(
            msg.contains("unknown variant") && msg.contains("bitbucket"),
            "error message should name the rejected variant; got: {msg}"
        );
    }

    #[test]
    fn git_provider_rejects_typo_with_case_mismatch() {
        // "GitHub" (mixed case) is not canonical and must be rejected —
        // deployed YAML/env is all lowercase (verified pre-migration grep).
        assert!(serde_json::from_str::<GitProvider>("\"GitHub\"").is_err());
        assert!(serde_json::from_str::<GitProvider>("\"GITLAB\"").is_err());
    }

    #[test]
    fn git_provider_default_is_gitlab() {
        assert_eq!(GitProvider::default(), GitProvider::Gitlab);
    }

    #[test]
    fn log_level_parses_all_standard_values() {
        for (s, expected) in [
            ("trace", LogLevel::Trace),
            ("debug", LogLevel::Debug),
            ("info", LogLevel::Info),
            ("warn", LogLevel::Warn),
            ("error", LogLevel::Error),
        ] {
            let parsed: LogLevel = serde_json::from_str(&format!("\"{s}\"")).unwrap();
            assert_eq!(parsed, expected, "failed to parse {s}");
        }
    }

    #[test]
    fn regression_log_level_accepts_uppercase() {
        assert_eq!(
            serde_json::from_str::<LogLevel>("\"WARN\"").unwrap(),
            LogLevel::Warn
        );
    }

    #[test]
    fn log_level_as_str_matches_serde_form() {
        for level in LOG_LEVELS {
            assert_eq!(
                serde_json::to_string(&level).unwrap(),
                format!("\"{}\"", level.as_str())
            );
            assert_eq!(level.to_string(), level.as_str());
        }
    }

    #[test]
    fn fallback_directive_defaults_to_info() {
        assert_eq!(LogLevel::fallback_directive(None), "info");
        assert_eq!(LogLevel::fallback_directive(Some(LogLevel::Info)), "info");
    }

    #[test]
    fn fallback_directive_honours_configured_level() {
        assert_eq!(LogLevel::fallback_directive(Some(LogLevel::Debug)), "debug");
        assert_eq!(LogLevel::fallback_directive(Some(LogLevel::Error)), "error");
    }

    #[test]
    fn fallback_directive_parses_as_env_filter() {
        for level in LOG_LEVELS {
            let directive = LogLevel::fallback_directive(Some(level));
            assert!(tracing_subscriber::EnvFilter::try_new(directive).is_ok());
        }
    }

    #[test]
    fn regression_default_log_filter_disables_gateway_debug() {
        use tracing_subscriber::{layer::SubscriberExt, EnvFilter, Registry};

        let config = crate::config::Config::default();
        let filter = EnvFilter::new(LogLevel::fallback_directive(config.log_level));
        let subscriber = Registry::default().with(filter);
        tracing::subscriber::with_default(subscriber, || {
            assert!(tracing::enabled!(target: "stoa_gateway", tracing::Level::INFO));
            assert!(!tracing::enabled!(target: "stoa_gateway", tracing::Level::DEBUG));
        });
    }

    #[test]
    fn log_format_rejects_unknown() {
        assert!(serde_json::from_str::<LogFormat>("\"xml\"").is_err());
    }

    #[test]
    fn environment_accepts_dev_staging_prod() {
        assert_eq!(
            serde_json::from_str::<Environment>("\"dev\"").unwrap(),
            Environment::Dev
        );
        assert_eq!(
            serde_json::from_str::<Environment>("\"staging\"").unwrap(),
            Environment::Staging
        );
        assert_eq!(
            serde_json::from_str::<Environment>("\"prod\"").unwrap(),
            Environment::Prod
        );
    }

    #[test]
    fn environment_rejects_unknown() {
        assert!(serde_json::from_str::<Environment>("\"mordor\"").is_err());
        assert!(serde_json::from_str::<Environment>("\"production\"").is_err());
        assert!(serde_json::from_str::<Environment>("0").is_err());
        assert!(serde_json::from_str::<Environment>("1").is_err());
        assert!(serde_json::from_str::<Environment>("\"0\"").is_err());
    }

    #[test]
    fn shadow_capture_source_is_kebab_case() {
        assert_eq!(
            serde_json::from_str::<ShadowCaptureSource>("\"envoy-tap\"").unwrap(),
            ShadowCaptureSource::EnvoyTap
        );
        assert_eq!(
            serde_json::from_str::<ShadowCaptureSource>("\"port-mirror\"").unwrap(),
            ShadowCaptureSource::PortMirror
        );
        // Snake-case form is NOT accepted (no implicit alias).
        assert!(serde_json::from_str::<ShadowCaptureSource>("\"envoy_tap\"").is_err());
    }

    #[test]
    fn supervision_tier_copilot_alias() {
        // Canonical snake_case form.
        assert_eq!(
            serde_json::from_str::<SupervisionDefaultTier>("\"copilot\"").unwrap(),
            SupervisionDefaultTier::Copilot
        );
        // Explicit alias from D.1 — parity with SupervisionTier::from_header.
        assert_eq!(
            serde_json::from_str::<SupervisionDefaultTier>("\"co-pilot\"").unwrap(),
            SupervisionDefaultTier::Copilot
        );
    }

    #[test]
    fn supervision_tier_all_canonical_variants() {
        assert_eq!(
            serde_json::from_str::<SupervisionDefaultTier>("\"autopilot\"").unwrap(),
            SupervisionDefaultTier::Autopilot
        );
        assert_eq!(
            serde_json::from_str::<SupervisionDefaultTier>("\"command\"").unwrap(),
            SupervisionDefaultTier::Command
        );
    }

    #[test]
    fn llm_proxy_provider_all_variants() {
        for (s, expected) in [
            ("anthropic", LlmProxyProvider::Anthropic),
            ("mistral", LlmProxyProvider::Mistral),
            ("openai", LlmProxyProvider::Openai),
        ] {
            let parsed: LlmProxyProvider = serde_json::from_str(&format!("\"{s}\"")).unwrap();
            assert_eq!(parsed, expected, "failed to parse {s}");
        }
    }

    #[test]
    fn llm_proxy_provider_rejects_unknown() {
        assert!(serde_json::from_str::<LlmProxyProvider>("\"google\"").is_err());
    }

    #[test]
    fn git_provider_display_matches_serde() {
        assert_eq!(GitProvider::Gitlab.to_string(), "gitlab");
        assert_eq!(GitProvider::Github.to_string(), "github");
    }

    #[test]
    fn environment_display_matches_serde() {
        assert_eq!(Environment::Dev.to_string(), "dev");
        assert_eq!(Environment::Staging.to_string(), "staging");
        assert_eq!(Environment::Prod.to_string(), "prod");
    }

    #[test]
    fn supervision_tier_display_matches_serde() {
        assert_eq!(SupervisionDefaultTier::Autopilot.to_string(), "autopilot");
        assert_eq!(SupervisionDefaultTier::Copilot.to_string(), "copilot");
        assert_eq!(SupervisionDefaultTier::Command.to_string(), "command");
    }
}
