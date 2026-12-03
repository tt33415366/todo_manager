# Token-only auth for a single owner, one token per Agent

The system has exactly one Human owner and no user accounts. Agents may connect from remote devices, so every request is authenticated by a bearer token: the Human signs in to the web UI with an Owner Token, and each Agent gets its own revocable Agent Token whose bound name is the Agent's identity in Activity records. We chose this over multi-user accounts (no requirement for teams, an order of magnitude more complexity) and over a shared token with self-reported Agent names (Activity attribution would be untrustworthy and a leak would force rotating every Agent). TLS is deliberately out of scope; deployments are expected to sit behind Tailscale or a reverse proxy.

## Consequences

- Adding a second Human later means introducing accounts and permissions, not just another token type.
- Tokens are stored only as hashes, so an Agent Token can be shown to the Human once, at issue time.
- Web sessions are signed with a key kept in `<data_dir>/session_secret`, not in the database. Restoring only the database from a backup signs the Human out, but a leaked database copy can never forge a session. On Windows the file's permissions come from the data dir's inherited ACL (chmod has no effect).
- Logout only clears the browser cookie; a stolen cookie stays valid until its expiry or `reset-owner-token`.
