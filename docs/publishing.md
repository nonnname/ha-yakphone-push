# Publish Yak Phone Push to Home Assistant Marketplace

## Prepare GitHub

Use the public, active repository `nonnname/ha-yakphone-push` with `main` as its default branch. Enable Issues and verify that GitHub detects the MIT license. Set the repository description to “Home Assistant integration for Yak Phone call and message notifications” and add topics such as `home-assistant`, `home-assistant-integration`, `yak-phone`, `voip`, and `push-notifications`.

The Marketplace installs the integration directory from the repository. The VoIP Stack blueprint is imported separately through the link in the README. Its source URL follows the default branch to support re-imports.

## Third-party rights and APNs

The installed integration directory includes the project's MIT license and the MIT notice for the [official push examples](https://github.com/HaoQiUK/yakphone-push/blob/e03d45d7d6c02a68369a6b572f7c9845497ac836/LICENSE). The App Store app has its own EULA.

The icons in `brand/` use the outline paths from [Tabler Icons Phone Incoming 3.34.1](https://cdn.jsdelivr.net/npm/@tabler/icons@3.34.1/icons/outline/phone-incoming.svg) by Paweł Kuna. The paths were recolored, placed on a blue rounded square, and rendered at 256 and 512 pixels. The [original MIT license](https://github.com/tabler/tabler-icons/blob/v3.34.1/LICENSE) is included in the installed directory as `LICENSE.tabler-icons`.

Apple requires APNs signing keys to remain private and limits their transfer under the Apple Developer Program License Agreement. The MIT license for the examples does not establish authorization to use an Apple signing credential. Keep the signer out of the repository and release assets. Before promoting direct APNs as generally available, confirm the supported signing arrangement with Yak Phone. [APNs token authentication](https://developer.apple.com/documentation/usernotifications/establishing-a-token-based-connection-to-apns) · [Apple Developer Program License Agreement](https://developer.apple.com/support/terms/apple-developer-program-license-agreement/)

## Validate and release

1. Push the release candidate and check the **Checks** workflow. Require passing tests, hassfest and the Marketplace validation job, which runs `hacs/action` with no ignored checks.
2. On Home Assistant, open the repository from the README's Marketplace link and confirm that it installs and that configuration opens. Exercise a call notification and a message on a test phone for each delivery mode available, then import the blueprint and check a call to the intended SIP account. The [testing guide](testing.md) covers the live PBX test.
3. After the checks pass, publish a full GitHub release from that commit with the tag matching `version` in the integration manifest (`0.2.0` for this release). Use [CHANGELOG.md](../CHANGELOG.md) for the release notes. The repository layout works without a ZIP asset.

## Submit to the default catalog

The repository owner or a major contributor can fork `hacs/default`, create a branch from `master`, and add `nonnname/ha-yakphone-push` alphabetically to the `integration` JSON list. Open the PR from a personal account with maintainer edits enabled. Fill out the template with the published release and links to the passing Marketplace validation and hassfest runs.

See the Home Assistant contributor guides for [custom integrations](https://contributors.home-assistant.io/marketplace/guides/integrations/), [validation](https://contributors.home-assistant.io/marketplace/reference/validation/), [releases](https://contributors.home-assistant.io/marketplace/guides/releases/) and [catalog submission](https://contributors.home-assistant.io/marketplace/guides/catalog/).
