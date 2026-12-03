INITIALIZE = {
    "protocolVersion": "2025-03-26",
    "capabilities": {},
    "clientInfo": {"name": "test", "version": "1"},
}


def test_initialize_advertises_tools_only(claude):
    capabilities = claude.rpc("initialize", INITIALIZE).json()["result"]["capabilities"]

    assert "tools" in capabilities
    for absent in ("prompts", "resources", "completions"):
        assert absent not in capabilities
