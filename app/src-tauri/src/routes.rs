//! IPC boundary: the production shell must expose the same actions as the UI.
use serde_json::Value;

pub const POST: &[&str] = &[
    "/api/ask", "/api/say", "/api/assistant", "/api/listen", "/api/cancel",
    "/api/voice/record", "/api/voice/import", "/api/speaker/enroll", "/api/speaker/test",
    "/api/speaker/forget", "/api/speaker/status", "/api/persona", "/api/persona/save",
    "/api/persona/delete", "/api/persona/export", "/api/persona/import", "/api/persona/attach",
    "/api/persona/restore", "/api/persona/download", "/api/avatar/motion", "/api/avatar/generate",
    "/api/avatar/options", "/api/avatar/finished", "/api/avatar/seated", "/api/avatar/resize", "/api/avatar/dismiss",
    "/api/avatar/interact", "/api/showcase",
    "/api/scenarios", "/api/settings/reload", "/api/schedule/cancel", "/api/audio/test",
    "/api/companion", "/api/textops", "/api/plugins", "/api/connections/test", "/api/media", "/api/minecraft",
    "/api/image/generate", "/api/factorio", "/api/minecraft/npc",
    "/api/telegram/account", "/api/discord/voice",
    "/api/personal",
];

pub fn post_allowed(path: &str) -> bool { POST.contains(&path) }
pub fn long_request(path: &str, body: &Value) -> bool {
    // HOI4 can perform several sequential MCP calls before replying to the UI.
    (path == "/api/factorio" && body.get("op").and_then(Value::as_str) == Some("hoi4-live"))
        || path.starts_with("/api/voice/") || path.starts_with("/api/speaker/") || matches!(path,
        "/api/audio/test" | "/api/plugins" | "/api/connections/test" | "/api/persona/export" |
        "/api/persona/import" | "/api/persona/attach" | "/api/persona/restore" | "/api/persona/download" |
        "/api/textops" | "/api/scenarios" | "/api/image/generate" | "/api/telegram/account" | "/api/discord/voice" | "/api/personal" | "/api/avatar/generate")
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn interactive_routes_reach_core_and_unrelated_paths_stay_blocked() {
        for path in ["/api/scenarios", "/api/settings/reload", "/api/plugins", "/api/avatar/resize", "/api/avatar/seated", "/api/avatar/interact", "/api/minecraft", "/api/telegram/account", "/api/discord/voice"] {
            assert!(post_allowed(path), "blocked: {path}");
        }
        for path in ["https://example.com", "/api/stop", "/api/../stop", "/api/plugins?op=install", "/api/browser-episode/agent"] { assert!(!post_allowed(path)); }
        assert!(long_request("/api/audio/test", &Value::Null));
        assert!(long_request("/api/plugins", &Value::Null));
    }

    #[test]
    fn hoi4_adapter_calls_use_the_extended_timeout() {
        let body = serde_json::json!({"op": "hoi4-live", "action": "connect"});
        assert!(long_request("/api/factorio", &body));
        assert!(!long_request("/api/factorio", &serde_json::json!({"op": "status"})));
        assert!(!long_request("/api/settings/reload", &body));
    }
}
