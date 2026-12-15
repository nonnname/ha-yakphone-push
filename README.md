# Yak Phone Push

A Home Assistant custom integration for direct Apple APNs or [Yak Phone Managed Relay](https://github.com/HaoQiUK/yakphone-push#relay-fallback). Send call notifications to one or more iPhones and ordinary messages to individual phones. Managed Relay requires Yak Phone Pro. The integration does not register SIP accounts, route audio or place calls.

Yak Phone Push is a community integration for Yak Phone by Hatch Co., Ltd. Download the [official iPhone app from the App Store](https://apps.apple.com/app/id6763033863) or visit the [Yak Phone website](https://app.yakteam.com/). The [official YakPhone Push examples](https://github.com/HaoQiUK/yakphone-push) document the self-hosted push protocol.

Requires Home Assistant 2026.11.0 or later and Yak Phone on an iPhone. The two delivery modes are configured per phone. Direct APNs also requires a production Self-Hosted Push export and the vendor's signing file.

<!-- ha-marketplace:exclude-start -->
## Installation

[![Open Yak Phone Push in Home Assistant Marketplace](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=nonnname&repository=ha-yakphone-push&category=integration)

Open the repository in **Settings → Marketplace** and select **Install**. Your Home Assistant instance may ask you to connect GitHub when adding the repository from a link.

For manual installation, copy `custom_components/yakphone_push` into the `custom_components` directory of your Home Assistant configuration and restart Home Assistant.
<!-- ha-marketplace:exclude-end -->

## Set up a phone

1. Open **Settings → Devices & services → Add integration → Yak Phone Push**.
2. Enter a device name. In Yak Phone open **Settings → Push Notifications** and copy the value labeled **VoIP Push Token**. Paste it into **Yak Phone Push Token**.
3. Set the sender SIP URI for messages and test calls. Use a single SIP address without a password. Bracket IPv6 hosts. A port and a transport parameter are optional. Replace the example address with your sender. Save. Enrollment validates the format locally and sends nothing.
4. Use **Add phone** for additional devices. To rotate a credential, reconfigure the existing phone. A blank token during reconfiguration keeps the old value.

The **Ring phone (test only)** button sends a real notification. It can wake a locked phone. There is no SIP call behind this test, so answering cannot connect audio. The phone may continue ringing until its local timeout.

## Self-Hosted Push via Apple APNs

1. In Yak Phone open **Push Notifications → Self-Hosted Push**. Use the production export for this iPhone.
2. Add or reconfigure the phone in Home Assistant. Enable **Self-Hosted Push (direct Apple APNs)** and paste the VoIP token and the Base64 `push_secret` from the export. For messages, also paste the `alert_token`.
3. The [official YakPhone Push example](https://github.com/HaoQiUK/yakphone-push#configure) includes a signing file for the production app. Place that file at `.secrets/yakphone-apns.txt` in your Home Assistant configuration directory. One signing file serves all configured phones. The export from step 1 supplies the credentials for each phone.
4. Press **Ring phone (test only)** and check the status. Then test a real call using the same automation. No external webhook or inbound port is required.

The integration expects the original signing file from upstream revision `e03d45d7d6c02a68369a6b572f7c9845497ac836` with SHA-256 `4370f1193f6c6218be2597091783921fefd95a85df64e0b8cf0a56c61144b411`. Keep its original line endings and restrict access to the Home Assistant process.

To return to Managed Relay, turn off direct delivery and leave the secret fields empty. This removes the phone's direct credentials. There is no automatic fallback.

Home Assistant encrypts the payload using the per-device secret. Apple receives the device token, app topic and encrypted envelope via HTTP/2. Keep the token and secret private. An incorrect secret of valid length can result in Apple accepting a push the phone cannot decrypt. Check the phone clock and re-export credentials if necessary.

If the status is `signer_unavailable`, check the signing file and reload the integration. For `provider_rejected`, check the system clock and upstream key status. For `invalid_device_token`, check the app environment and token type. Messages require an alert token and must fit the encrypted APNs payload limit.

## VoIP Stack automation

VoIP Stack routes the SIP call. Yak Phone Push sends the notification that wakes Yak Phone, which then registers with the PBX. For sleeping SIP phones, use a VoIP Stack build that includes late registration and SIP contact changes during ringing. The fix was merged into upstream `dev` for **2026.12.1**. See the [merged change](https://github.com/n-IA-hane/esphome-intercom/pull/187) and the [VoIP Stack setup guide](https://github.com/n-IA-hane/esphome-intercom/blob/dev/docs/USER_GUIDE.md#receive-calls-on-a-sleeping-sip-phone).

[![Import the VoIP Stack blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fnonnname%2Fha-yakphone-push%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fvoip_stack_incoming_call.yaml)

1. Configure Yak Phone to register with the receiving VoIP Stack SIP account. Confirm that the iPhone can reach the SIP server from the networks where it will receive calls. For a private SIP server, this may require a VPN. Add the iPhone to Yak Phone Push using the [phone setup](#set-up-a-phone) above.
2. **Enable Call Popups on the same receiving SIP account.** This keeps the call active while Yak Phone wakes and registers, even with no browser dashboard cards open. Another reachable destination can also keep the call active. If the PBX takes the account's unavailable route and ends the call, a later registration cannot recover it.
3. Import the [blueprint](blueprints/automation/voip_stack_incoming_call.yaml) and create an automation from **VoIP Stack — Yak Phone incoming call**. For manual import, copy the YAML file to `blueprints/automation/yakphone_push/` in your Home Assistant configuration directory and reload automations.
4. Choose the receiving **SIP account**, the **Yak Phone devices** to ring, and the **SIP domain** for the caller URI. Omit the scheme and use brackets around IPv6 addresses, for example `[2001:db8::1]`. Save and enable the automation.
5. Lock the iPhone and call the account through the PBX. Check that the call can be answered and that audio works in both directions. The blueprint needs data from a real incoming call. Use **Ring phone (test only)** to check push delivery on its own.

The trigger is `voip_stack.call_received` with `destination_account`. It qualifies every new call offer for that account, including when a SIP registration is still present. The blueprint forwards the PBX call ID for deduplication and uses caller details to build the SIP URI.

For other SIP integrations, use the blueprint as an example. Create an automation with their incoming-call trigger and pass the caller details, call ID and selected phones to `yakphone_push.incoming_call`.

### Tested VoIP Stack setup

We tested calls from a Home Assistant browser client to Yak Phone on a locked iPhone over 5G and NetBird. The setup used Home Assistant Core 2026.12.2, a 0.2.0 development build of Yak Phone Push with Direct APNs, and VoIP Stack 2026.12.0 with the mobile-call changes in commit `ad9202a`. SIP used UDP, with a 32-second initial INVITE timeout and a 120-second ringing timeout. The tests covered a call without an existing SIP registration, answering after 20 seconds, two-way audio, hangup from either side, and immediate redial. The test caller was the browser client. See the [test report in the upstream PR](https://github.com/n-IA-hane/esphome-intercom/pull/187).

The VoIP Stack maintainer separately verified late registration and two-way audio with Call Popups enabled, no open browser cards and no initial SIP contact. See the [maintainer's test report](https://github.com/n-IA-hane/esphome-intercom/pull/187#issuecomment-7728922358).

### Troubleshoot a call stuck on Connecting

- Check the automation trace for the matching call and the phone's delivery status. An accepted push confirms provider acceptance. The SIP logs show whether the iPhone registered and whether the PBX sent an INVITE to its current contact while the call was still ringing.
- Verify that the iPhone can reach the SIP server over the expected network or VPN, and that Call Popups is enabled for the receiving account if it has no other reachable destination.
- In our 5G and NetBird setup, using a reachable numeric IP address in both Yak Phone's SIP server setting and the blueprint's SIP domain made calls reliable. Try this as a comparison if a hostname leaves the call on **Connecting**. The cause was unresolved in that setup.

## Actions

To wake Yak Phone when someone calls from the front door intercom, select **Yak Phone Push → Incoming call** in your automation and choose the phones to ring. The action accepts device IDs in the data or target. Use a unique call ID for each call. If omitted, one ID is generated per invocation.

```yaml
action: yakphone_push.incoming_call
data:
  device_id:
    - REPLACE_WITH_DEVICE_ID
  caller_uri: "sip:front-door@example.invalid"
  caller_name: "Front door intercom"
  call_id: "replace-with-intercom-call-id"
```

To send a message when someone rings the doorbell, choose the phone's notification entity.

```yaml
action: notify.send_message
target:
  entity_id: notify.example_phone
data:
  title: "Front door"
  message: "Someone rang the doorbell."
```

## Delivery and privacy

- In Managed Relay mode the relay receives the selected phone's credential, sender details and either a call ID or message contents. Home Assistant stores the credential with its configuration. Restrict access to configuration files and backups. Never paste the credential into an automation, issue or screenshot.
- Each phone suppresses repeated call IDs for 120 seconds from the first attempt. Concurrent requests share a single result. A definitive rejection or a failed connection before transmission allows an explicit retry. Ambiguous failures retain the original outcome for the rest of the window. The integration never retries automatically. Messages are independent.
- A delivery error for one valid phone does not stop the other selected phones. Review the status sensor on each device. Missing, disabled or unavailable phones count towards the final error after the remaining recipients have been attempted. A permission failure on an active device stops the entire request before any delivery.
- **Accepted** means the configured provider accepted a request. It does not confirm delivery, registration, an answered call or audio. A timeout after eight seconds leaves delivery uncertain. This HTTP timeout is independent of SIP timers.
- Diagnostic sensors report the latest completed attempt, status, HTTP latency and error count. Editing a phone preserves the counters and duplicate reservations of phones with unchanged credentials. Replacing a credential resets that phone. A manual integration reload or a Home Assistant restart clears all in-memory delivery state.

## Licensing

The integration is distributed under the [MIT License](LICENSE). The [upstream MIT notice](custom_components/yakphone_push/LICENSE.yakphone-push) accompanies the direct APNs implementation. Yak Phone is distributed separately through the App Store under the [Apple Standard EULA](https://www.apple.com/legal/internet-services/itunes/dev/stdeula/). See the [Yak Phone privacy policy](https://www.yakteam.com/privacy/yakphone) for its description of app and relay data handling.

The integration icon adapts [Phone Incoming from Tabler Icons 3.34.1](https://cdn.jsdelivr.net/npm/@tabler/icons@3.34.1/icons/outline/phone-incoming.svg) by Paweł Kuna. The [Tabler MIT license](custom_components/yakphone_push/LICENSE.tabler-icons) ships with the integration.

## Removal

Disable or remove automations that use Yak Phone Push, then delete the integration in **Settings → Devices & services**. Uninstall its files from Marketplace, or remove `custom_components/yakphone_push` for a manual installation. Restart Home Assistant when prompted. If you installed the optional blueprint or APNs signing file, you can remove them separately when they are no longer in use.

Report issues on the [GitHub issue tracker](https://github.com/nonnname/ha-yakphone-push/issues). See [testing](docs/testing.md) for the local test procedure.
