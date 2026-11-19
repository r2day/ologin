# ologin

微信小程序登录、AccessToken 和小程序码。member-api 引用本模块。

`GetSession` 在微信返回错误码时仍返回 nil error。`GetWxaCodeUnLimit` 会把图片写到当前目录的 `output.jpg`。见 [docs/optimization-2026-11-19.md](docs/optimization-2026-11-19.md)。

## 优化（2026-11-19）

问题和改造步骤见 [docs/optimization-2026-11-19.md](docs/optimization-2026-11-19.md)。总览在 [r2day/docs](https://github.com/r2day/docs/blob/main/architecture/2026-11-19-api-optimization.md)。
