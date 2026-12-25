import {Config} from '@remotion/cli/config';

// CF-217 渲染配置：1080p30 H.264，高质量且体积可控
Config.setVideoImageFormat('jpeg');
Config.setJpegQuality(92);
Config.setCodec('h264');
Config.setCrf(21);
Config.setPixelFormat('yuv420p');
Config.setOverwriteOutput(true);
// 32 核机器实测：并发 8–10 时 1080p 约 5 fps（默认并发过低会慢数倍）
Config.setConcurrency(10);
// 使用本机已安装的 Chrome，避免首次渲染时再下载浏览器
if (process.env.REMOTION_BROWSER) {
  Config.setBrowserExecutable(process.env.REMOTION_BROWSER);
}
