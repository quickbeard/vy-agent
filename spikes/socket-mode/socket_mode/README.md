# Teams socket mode's transport, from Microsoft's Teams SDK for Python

The seven Python files here, apart from `__init__.py`, are copied unchanged from Microsoft's Teams
SDK for Python, under the MIT License in `LICENSE`:

- Repository: https://github.com/microsoft/teams.py
- Tag `v2.2.2`, commit `336cdac9f247c436bcbcdbc4927a398d31d80949`
- Folder: `packages/apps/src/microsoft_teams/apps/socket_mode/`
- Files: `connection.py`, `envelope.py`, `geo_socket.py`, `negotiate.py`, `signalr.py`,
  `transport.py`, `types.py`

They match the `microsoft-teams-apps` 2.2.2 package on PyPI apart from line endings (the
package's are CRLF), and one comment added in `negotiate.py`: a Semgrep suppression with its
reason, since the rule takes a log line that prints a URL without its query, and a flag, for a
token leak. They need only `httpx2` and `websockets`. The eighth file of that folder,
`adapter.py`, connects them to the rest of the Teams SDK; `../agents_host.py` replaces it with a
connection to the Agents SDK.

Don't edit them otherwise: to update, copy the same files from a newer tag, add that comment
again, and change the commit above.
Ruff skips this folder (`../pyproject.toml`), since its rules are this project's, not Microsoft's.
