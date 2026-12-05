// Personal / Local Dual-Platform HD build profile.
//
// Local builds are unsigned by design (forceCodeSigning: false, and
// signAndEditExecutable: false removes the signtool step). The upstream
// `beforePack` hook (scripts/native-core-before-pack.cjs) additionally demands
// the author's private-PKI root certificate, which is not published in the
// repo (desktop/resources/signing/ is empty apart from .gitkeep) — it exists
// only to stage evidence for signed release builds.
//
// Wire beforePack to a local variant that keeps every meaningful check
// (backend exe present, native components present, no legacy WCDB runtime,
// production manifest valid) but skips the private-PKI staging step that
// cannot succeed without those unpublished certificates.

const path = require('path');
const original = require('./package.json').build;

const localBeforePack = path.join(__dirname, 'scripts', 'local-before-pack.cjs');

const win = {
  ...original.win,
  forceCodeSigning: false,
  signAndEditExecutable: false,
};
delete win.signtoolOptions;
delete win.signExts;

const mac = {
  ...original.mac,
  identity: null,
  sign: null,
  hardenedRuntime: false,
  gatekeeperAssess: false,
  target: ['dmg', 'zip'],
};

module.exports = {
  ...original,
  appId: 'local.wechatdataanalysis.hd',
  productName: 'WeChatDataAnalysis-HD',
  artifactName: process.platform === 'darwin'
    ? 'WeChatDataAnalysis-HD-mac-${arch}.${ext}'
    : 'WeChatDataAnalysis-2.6.0-HD2-Setup.${ext}',
  extraMetadata: {
    name: 'wechat-data-analysis-hd',
    version: '2.6.0-hd.2',
    localImageQualityBuild: true,
  },
  beforePack: localBeforePack,
  publish: null,
  win,
  mac,
  nsis: {
    oneClick: false,
    allowToChangeInstallationDirectory: true,
    deleteAppDataOnUninstall: false,
    runAfterFinish: false,
    installerIcon: original.nsis?.installerIcon,
    uninstallerIcon: original.nsis?.uninstallerIcon,
  },
};
