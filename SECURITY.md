# Security

This is a lab. Run it on your own machine or a disposable VM.

- **Docker socket.** `operator` and `chaos` mount `/var/run/docker.sock`, which is equivalent
  to root on the host. Both only list and act on containers labelled with the compose project
  `shl`, but the socket itself is not restricted. Do not expose ports 8090 (chaos) or 9200
  (operator) beyond localhost; the compose file binds everything to `127.0.0.1`.
- **Chaos hooks.** The API's `/_chaos/*` routes answer 404 unless `CHAOS_TOKEN` is set, and
  require it in a header. The default token is for the lab only.
- **Model summary.** Off unless `SHL_LLM_API_KEY` is set. The key is read from the environment,
  never written to reports. The model sees the closed incident's timeline and nothing else, and
  never chooses actions.
- **Credentials.** Database credentials in the compose file are lab defaults.

Report a problem: stanisic.dev@gmail.com
