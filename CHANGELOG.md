# Changelog

## 0.2.0

- Add interface translations for all 65 Home Assistant frontend locales.

- Add per-phone encrypted direct APNs delivery for production Yak Phone calls and messages.
- Keep existing devices on Managed Relay until explicitly reconfigured.
- Recover direct delivery after the signing file is installed and release the APNs client when the last direct phone switches modes or is removed.
- Deliver to authorized phones when a selected device is no longer available.

## 0.1.0

- Add manual enrollment for multiple Yak Phone devices using Managed Relay.
- Support call notifications, ordinary messages, a test button and delivery diagnostics.
- Include a VoIP Stack automation blueprint that matches the receiving SIP account.
- Preserve SIP identifiers and deliver to available phones even when another device is missing.
- Share concurrent requests per phone, preserve delivery state across configuration edits and reject credentials in SIP addresses.
