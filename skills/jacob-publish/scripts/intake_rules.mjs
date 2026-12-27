// An ephemeral package arrives over a pipe. No settings or browser state are loaded.
import { defaultConfig } from "../vendor/oil/lib/config.mjs";
import {
  readPackage, validateDouyinPackage, validateBilibiliPackage,
  validateWechatChannelsPackage, validateYoutubePackage,
} from "../vendor/oil/lib/content-package.mjs";
import { inspectMediaFile, validateMediaForPlatform } from "../vendor/oil/lib/media.mjs";

const targets = new Map([
  ["douyin", validateDouyinPackage], ["bilibili", validateBilibiliPackage],
  ["wechat_channels", validateWechatChannelsPackage], ["youtube", validateYoutubePackage],
]);
const platform = process.argv[2];
try {
  if (!targets.has(platform)) throw new Error("Unknown target");
  const pkg = readPackage("/dev/stdin", { config: defaultConfig() });
  const errors = [
    ...targets.get(platform)(pkg),
    ...validateMediaForPlatform(pkg, platform, inspectMediaFile(pkg.videoPath)),
  ];
  console.log(JSON.stringify({ valid: errors.length === 0, errors }));
} catch {
  console.log(JSON.stringify({ valid: false, errors: ["本机平台校验无法读取包或媒体"] }));
}
