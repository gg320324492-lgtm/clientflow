export const messages: Record<string, string> = {
  "auth.login.loading": "正在加载登录页…",
  "auth.login.title": "登录 ClientFlow 工作台",
  "auth.login.lead": "使用当前工作区的身份提供方继续。",
  "auth.login.devBannerTitle": "开发模式登录（mock）",
  "auth.login.devBannerBody":
    "当前认证由后端 mock provider 提供，仅用于本地开发与测试。后端在 staging / production 环境会拒绝以 mock 提供方启动；本页面不处理任何真实凭据。",
  "auth.login.targetPrefix": "登录后将回到：",
  "auth.login.redirecting": "正在跳转…",
  "auth.login.submit": "以开发身份进入工作台",
  "auth.login.footnote":
    "OD-17 确定真实身份提供方后，只需更换后端认证配置；本页面与会话处理保持不变。",

  "auth.guard.checking": "正在验证登录状态…",
  "auth.guard.redirecting": "正在跳转到登录页…",
  "auth.guard.forbiddenTitle": "没有访问权限",
  "auth.guard.forbiddenMessage": "当前账号没有进入工作台的权限，请联系管理员。",
  "auth.guard.switchAccount": "切换账号",

  "auth.logout.pending": "正在退出…",
  "auth.logout.action": "退出登录",

  // CF-216：企业级登录页品牌面板
  "auth.login.brandEyebrow": "企业版 · 运营工作台",
  "auth.login.brandHeadline": "CRM 之上的 AI 线索运营层",
  "auth.login.brandPointLeads": "线索入站与资格判定",
  "auth.login.brandPointReviews": "人工复核与通信许可",
  "auth.login.brandPointAutomation": "全程可追踪、可恢复、可擦除",
  "auth.login.brandEnv": "本地开发与测试环境 · 真实凭据不经过本页面",
  "auth.login.formEyebrow": "登录",
  "auth.login.environmentTitle": "环境说明",
  "auth.login.brandCopyright": "© 2026 ClientFlow · 企业版工作台",
};
