# Testing

Use Python 3.14 and an isolated environment. Run from the repository root.

```sh
python -m pip install -r requirements-test.txt
python -m pytest -q
ruff check custom_components tests
ruff format --check custom_components tests
```

The tests use synthetic device credentials and substitute the HTTP client. The lifecycle test runs Home Assistant registries and flows in a temporary configuration directory. It exercises the blueprint with simulated trigger data. It does not load a SIP server.

For device testing, compare a real call to the chosen account with a call to a different account. Confirm that only the first produces a relay request. Repeat with an active registration and with zero contacts while another destination holds the call open. Check that the selected phone rings once. Wait 15 seconds before answering, verify audio in both directions, hang up and call again immediately. Record relative times for registration, INVITE, ringing and answer. Keep tokens, personal addresses and raw logs private.
