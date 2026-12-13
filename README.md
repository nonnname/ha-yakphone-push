# Yak Phone Push

A Home Assistant custom integration for [Yak Phone Managed Relay](https://github.com/HaoQiUK/yakphone-push#relay-fallback). Send call notifications to one or more iPhones and ordinary messages to individual phones. Requires Yak Phone Pro. The integration does not register SIP accounts, route audio or place calls.

## Local installation

1. Copy only `custom_components/yakphone_push` into the `custom_components` folder of your Home Assistant configuration. Restart Home Assistant.
2. Open **Settings → Devices & services → Add integration → Yak Phone Push**.
3. Enter a device name. In Yak Phone open **Settings → Push Notifications** and copy the value labeled **VoIP Push Token**. Paste it into **Yak Phone Push Token**.
4. Set the sender SIP URI for messages and test calls. Use a single SIP address without a password. Bracket IPv6 hosts. A port and a transport parameter are optional. Replace the example address with your sender. Save. Enrollment validates the format locally and sends nothing.
5. Use **Add phone** for additional devices. To rotate a credential, reconfigure the existing phone. A blank token during reconfiguration keeps the old value.

The **Ring phone (test only)** button sends a real notification. It can wake a locked phone. There is no SIP call behind this test, so answering cannot connect audio. The phone may continue ringing until its local timeout.

## VoIP Stack automation

The optional [blueprint](blueprints/automation/voip_stack_incoming_call.yaml) creates a standard Home Assistant automation. The integration works independently of VoIP Stack.

1. Copy the YAML file to `blueprints/automation/yakphone_push/` under your Home Assistant configuration directory. Reload automations or restart Home Assistant.
2. Create an automation from **VoIP Stack — Yak Phone incoming call**.
3. Choose the receiving **SIP account** device, one or more **Yak Phone devices** and the **SIP domain** without a scheme. Save and enable the automation.
4. Call that account through the PBX. The automation needs real trigger data. Running its actions manually skips that context.

The trigger is `voip_stack.call_received` with `destination_account`. Every new call to that account qualifies, even when a previous SIP registration is still valid. The sender can be a browser, a phone or a door station. The blueprint preserves the PBX call ID and display name as text. It builds the SIP URI from the calling number, account username or extension and the selected domain. A numeric caller without a separate display name can supply the number. If no address is available, the SIP user is anonymous.

The PBX must keep the offer alive until the phone registers and send an INVITE to the reachable contact. Keep a working parallel destination if your PBX otherwise ends the call immediately. Check the automation trace, relay status and SIP logs separately. The push action cannot cancel a previously delivered alert.

## Actions

In the action editor select **Yak Phone Push → Incoming call** and explicitly select the devices. The action accepts device IDs in the data or target. Use a unique call ID for each call. If omitted, one ID is generated per invocation.

```yaml
action: yakphone_push.incoming_call
data:
  device_id:
    - REPLACE_WITH_DEVICE_ID
  caller_uri: "sip:100@example.invalid"
  caller_name: "Reception"
  call_id: "replace-with-current-call-id"
```

For messages choose the phone's notification entity.

```yaml
action: notify.send_message
target:
  entity_id: notify.example_phone
data:
  title: "Reception"
  message: "Your visitor has arrived."
```

## Delivery and privacy

- The relay receives the selected phone's credential, sender details and either a call ID or message contents. Home Assistant stores the credential with its configuration. Restrict access to configuration files and backups. Never paste the credential into an automation, issue or screenshot.
- Each phone suppresses repeated call IDs for 120 seconds from the first attempt. Concurrent requests share a single result. A definitive rejection or a failed connection before transmission allows an explicit retry. Ambiguous failures retain the original outcome for the rest of the window. The integration never retries automatically. Messages are independent.
- A delivery error for one valid phone does not stop the other selected phones. Review the status sensor on each device. Missing, disabled or unavailable phones count towards the final error after the remaining recipients have been attempted. A permission failure on an active device stops the entire request before any delivery.
- **Accepted** means the relay accepted a request. It does not confirm delivery, registration, an answered call or audio. A timeout after eight seconds leaves delivery uncertain. This HTTP timeout is independent of SIP timers.
- Diagnostic sensors report the latest completed attempt, status, HTTP latency and error count. Editing a phone preserves the counters and duplicate reservations of phones with unchanged credentials. Replacing a credential resets that phone. A manual integration reload or a Home Assistant restart clears all in-memory delivery state.

See [testing](docs/testing.md) for the local test procedure.
