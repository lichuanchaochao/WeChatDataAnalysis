// Local (unsigned) packaging hook.
//
// Replaces scripts/native-core-before-pack.cjs for the `local-hd-build`
// profile. Upstream's hook additionally calls stageWindowsPrivatePkiEvidence /
// stageMacosPrivatePkiEvidence, which require the author's private-PKI root
// certificate to be present on disk and to match a pinned SHA-256. Those
// certificates are deliberately not published (desktop/resources/signing/
// contains only .gitkeep), so that step can never succeed in a local build.
//
// Everything that actually protects the packaged app is still enforced here by
// delegating to upstream's validatePackagedBackend():
//   - the PyInstaller backend executable exists
//   - every pinned wechatdb native component exists
//   - no legacy WCDB runtime sneaks in
//   - the native manifest passes nativeCoreProductionManifestErrors()
//   - Windows: assertWindowsNativeAsrCapability()
//
// Only the signing-evidence staging is skipped, which is irrelevant because
// local-hd-build sets forceCodeSigning: false and
// signAndEditExecutable: false.

const { validatePackagedBackend } = require("./native-core-before-pack.cjs");

async function beforePack(context) {
  const platform =
    context?.electronPlatformName ||
    context?.packager?.platform?.nodeName ||
    process.platform;

  const validated = validatePackagedBackend({ platform });

  console.log(
    `[local-before-pack] validated ${platform} backend; ` +
      `skipping private-PKI signing evidence (local unsigned build)`
  );

  return validated;
}

exports.default = beforePack;
