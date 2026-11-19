# 2026-11-19 扫描：问题与优化步骤

只读扫描 `origin/main`。本文不记录密钥明文。总览见 [r2day/docs](https://github.com/r2day/docs/blob/main/architecture/2026-11-19-api-optimization.md)。

微信小程序登录和码。member-api 的 `go.mod` require 本模块。本次不包含工作区里未提交的 `wx/login.go`。

## 问题

### P1 登录没有检查微信错误码

`wx/login.go` 的 `GetSession` 已改用 `url.Values`，HTTP 状态不是 200 会返回错误，传输错误会 `stripURL`。JSON 里 `errcode != 0` 或 `openid` 为空时仍然 `return resp, nil`。调用方若只看 `error`，会把失败登录当成成功。

请求用的是 `http.DefaultClient`，没有超时。AppSecret 仍在查询字符串里。错误对象已去掉 URL。

### P1 小程序码函数写死文件并退出进程

`wx/code.go` 的 `GetWxaCodeUnLimit` 使用 `http.Post`（没有超时）。状态码检查仍被注释掉。随后 `os.Create("output.jpg")`。创建或写入失败时 `log.Fatal`，库会把 API 进程杀掉。函数最后 `return []byte(""), nil`，调用方拿不到图片字节。

### P1 AccessToken 请求没有超时

`wx/auth.go` 的 `getWxaAccessToken` 仍用 `http.Get`（旁边有 `nolint:noctx`）。传输错误已 `stripURL`。失败时循环 3 次，仍然没有超时。`GetWxaAccessTokenWithCache` 没有单飞。`ExpiresIn` 小于 300 秒时，缓存时间是负数。

## 步骤

1. `GetSession` 在 `errcode != 0` 或 `openid` 为空时返回错误。给客户端加超时，不要用 `DefaultClient`。补一条微信错误响应的测试。
2. `GetWxaCodeUnLimit` 用带超时的 `http.Client`，检查状态码，把图片字节返回给调用方。不要 `os.Create`，不要 `log.Fatal`。
3. AccessToken 换成带 `context` 和超时的客户端。缓存用单飞。`ExpiresIn` 小于 300 时不要用负数 TTL。
4. 新日志只打 appId 和错误码。不要把 `stripURL` 去掉。
