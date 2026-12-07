// Local (unsigned) packaging hook.
//
// Replaces scripts/native-core-before-pack.cjs for the `local-hd-build`
// profile. Always requires the PyInstaller backend executable, and runs the
// upstream closed-source native-core checks if present, without letting a
// missing/expired closed-source binary block a local open-source build.

const fs = require("fs");
const path = require("path");
const { validatePackagedBackend } = require("./native-core-before-pack.cjs");

async function beforePack(context) {
  const platform =
    context?.electronPlatformName ||
    context?.packager?.platform?.nodeName ||
    process.platform;

  const backendExecutable = path.join(
    __dirname,
    "..",
    "resources",
    "backend",
    platform === "win32" ? "wechat-backend.exe" : "wechat-backend"
  );
  if (!fs.existsSync(backendExecutable)) {
    throw new Error(`Missing backend executable: ${backendExecutable}`);
  }

  try {
    const validated = validatePackagedBackend({ platform });
    console.log(
      `[local-before-pack] validated ${platform} backend; ` +
        `skipping private-PKI signing evidence (local unsigned build)`
    );
    return validated;
  } catch (err) {
    console.warn(
      `[local-before-pack] closed-source native-core validation skipped in local build: ${err?.message || err}`
    );
    return { platform, openSourceFallbackOnly: true };
  }
}

exports.default = beforePack;
