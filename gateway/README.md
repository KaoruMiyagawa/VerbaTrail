# VerbaTrail 云端薄网关（Cloudflare Workers）

这个目录用于把你的大模型 API Key 安全藏在云端，让普通用户打开 VerbaTrail 就能零配置使用 AI 写作精批与学习计划，同时通过设备 + IP 双限额防止被刷。

## 3 分钟部署步骤

```bash
cd gateway
npx wrangler login
npx wrangler kv namespace create QUOTA_KV
```

1. 把上一步生成的 KV Namespace ID 填进 `wrangler.toml` 并取消 `[[kv_namespaces]]` 注释。
2. 把你的真实 DeepSeek（或 OpenAI 兼容服务）密钥写入 Cloudflare 加密环境变量（**绝不写入代码仓库**）：

```bash
npx wrangler secret put UPSTREAM_API_KEY
```

3. 部署上线：

```bash
npx wrangler deploy
```

4. 部署完成后会得到一个地址（如 `https://verbatrail-gateway.<你的子域>.workers.dev`），在 VerbaTrail 后端 `.env` 中配置：

```env
MODEL_ACCESS_MODE=managed
MANAGED_GATEWAY_URL=https://verbatrail-gateway.<你的子域>.workers.dev/v1
MANAGED_GATEWAY_MODEL=deepseek-chat
```

配置后，所有新用户默认零配置直连该网关；断网或达到每日免费额度（默认每设备 10 次/天）时，客户端会自动无缝降级为本地规则模式。
