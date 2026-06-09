# Remote Ollama LLM Server Setup

本文件給另一台 PC 上的 agent 使用。目標是在 `PC-A` 跑 Ollama LLM server，並讓本專案所在的 `PC-B` 透過 HTTP API 呼叫它。

```text
PC-A: Ollama LLM server
PC-B: UR5 Gazebo / ROS 2 / Web Task UI / task_executor

PC-B -> http://PC-A_IP:11434 -> Ollama API
```

## Variables

執行前請先確認這些值：

```bash
export OLLAMA_SERVER_IP="<PC-A_IP>"
export UR5_CLIENT_IP="<PC-B_IP>"
export OLLAMA_MODEL="qwen3.5:27b-q4_K_M"
export OLLAMA_PORT="11434"
```

若不確定 IP，可在各自電腦執行：

```bash
hostname -I
```

## PC-A: Install Ollama Server

### 1. Install Ollama

Ubuntu/Linux:

```bash
curl -fsSL https://ollama.com/install.sh | sh
```

確認安裝：

```bash
ollama --version
```

### 2. Pull Model

```bash
ollama pull "${OLLAMA_MODEL}"
```

確認模型存在：

```bash
ollama list
```

### 3. Expose Ollama On LAN

Ollama 預設只聽 localhost。要讓 `PC-B` 呼叫，server 必須綁定到 LAN interface。

若使用 systemd service，建立 override：

```bash
sudo systemctl edit ollama
```

填入：

```ini
[Service]
Environment="OLLAMA_HOST=0.0.0.0:11434"
```

套用：

```bash
sudo systemctl daemon-reload
sudo systemctl restart ollama
sudo systemctl status ollama --no-pager
```

確認 port 有在聽：

```bash
ss -ltnp | grep 11434
```

若不是 systemd，手動測試可用：

```bash
OLLAMA_HOST=0.0.0.0:11434 ollama serve
```

### 4. Configure Firewall

只允許 `PC-B` 呼叫 Ollama API：

```bash
sudo ufw allow from "${UR5_CLIENT_IP}" to any port "${OLLAMA_PORT}" proto tcp
sudo ufw status numbered
```

如果不限制哪些電腦可以連 `PC-A`，這一步可以略過；但要注意兩件事：

- 如果 `PC-A` 的 firewall 本來就是關的，跳過第 4 步通常就能連。
- 如果 `PC-A` 的 firewall 已啟用，而且預設擋 incoming，那仍要開 port，只是可以開給整個區網或所有來源。

開給所有來源：

```bash
sudo ufw allow 11434/tcp
```

比較安全一點是開給同一個區網：

```bash
sudo ufw allow from 192.168.1.0/24 to any port 11434 proto tcp
```

不建議把 `11434` 暴露到公網，因為 Ollama API 預設沒有帳密。

若 `ufw` 尚未啟用，請先確認不會影響 SSH 後再啟用：

```bash
sudo ufw allow ssh
sudo ufw enable
```

不要把 `11434` 直接開到公網。Ollama API 預設沒有帳密保護。

### 5. Test Locally On PC-A

```bash
curl "http://127.0.0.1:${OLLAMA_PORT}/api/tags"
```

測試生成：

```bash
curl "http://127.0.0.1:${OLLAMA_PORT}/api/generate" \
  -H "Content-Type: application/json" \
  -d "{
    \"model\": \"${OLLAMA_MODEL}\",
    \"prompt\": \"請回覆 pong\",
    \"stream\": false
  }"
```

## PC-B: Configure UR5 Project Client

### 1. Test Network Access

在 `PC-B` 執行：

```bash
curl "http://${OLLAMA_SERVER_IP}:${OLLAMA_PORT}/api/tags"
```

測試生成：

```bash
curl "http://${OLLAMA_SERVER_IP}:${OLLAMA_PORT}/api/generate" \
  -H "Content-Type: application/json" \
  -d "{
    \"model\": \"${OLLAMA_MODEL}\",
    \"prompt\": \"請回覆 pong\",
    \"stream\": false
  }"
```

若這裡失敗，先檢查：

- `PC-A` 的 `OLLAMA_HOST` 是否是 `0.0.0.0:11434`
- `PC-A` firewall 是否允許 `PC-B_IP`
- 兩台 PC 是否在同一個 LAN/VPN
- `OLLAMA_SERVER_IP` 是否填錯

### 2. Configure Project `.env`

在本專案根目錄 `/home/r2-public-pc/workspace/ur5_gazebo` 的 `.env` 加入或更新：

```bash
OLLAMA_URL=http://<PC-A_IP>:11434
OLLAMA_NUM_CTX=16384
```

範例：

```bash
OLLAMA_URL=http://192.168.1.50:11434
OLLAMA_NUM_CTX=16384
```

若 `.env` 由 Web UI 啟動流程讀取，重啟 Web UI。若是 shell 直接執行，也可以手動 export：

```bash
export OLLAMA_URL="http://${OLLAMA_SERVER_IP}:${OLLAMA_PORT}"
export OLLAMA_NUM_CTX="16384"
```

### 3. Test Planner CLI

在 `PC-B` 的專案環境中執行：

```bash
ros2 run task_executor generate_skill_plan.py \
  "把藍色方塊疊到綠色方塊上" \
  --provider ollama \
  --model "${OLLAMA_MODEL}" \
  --ollama-url "http://${OLLAMA_SERVER_IP}:${OLLAMA_PORT}" \
  --ollama-num-ctx 16384
```

如果只想確認 prompt，不呼叫遠端模型：

```bash
ros2 run task_executor generate_skill_plan.py \
  "把藍色方塊疊到綠色方塊上" \
  --provider ollama \
  --model "${OLLAMA_MODEL}" \
  --dry-run
```

## Optional: Preload Model

在 `PC-A` 上可先送一個空 prompt，讓模型載入 VRAM/RAM：

```bash
curl "http://127.0.0.1:${OLLAMA_PORT}/api/generate" \
  -H "Content-Type: application/json" \
  -d "{
    \"model\": \"${OLLAMA_MODEL}\",
    \"prompt\": \"\",
    \"stream\": false,
    \"keep_alive\": \"30m\"
  }"
```

查看正在載入的模型：

```bash
curl "http://127.0.0.1:${OLLAMA_PORT}/api/ps"
```

## Troubleshooting

### `connection refused`

可能原因：

- Ollama service 沒有啟動。
- `OLLAMA_HOST` 還是 localhost。
- firewall 擋住。
- IP 或 port 錯誤。

檢查：

```bash
sudo systemctl status ollama --no-pager
ss -ltnp | grep 11434
sudo ufw status numbered
```

### `model not found`

在 `PC-A` 執行：

```bash
ollama list
ollama pull "${OLLAMA_MODEL}"
```

### Planner Output Truncated Or Only `{`

增加 context window：

```bash
export OLLAMA_NUM_CTX=16384
```

CLI 也可指定：

```bash
--ollama-num-ctx 16384
```

如果仍失敗，改用較強或較穩定的模型，或增加 `--num-predict`。

### Slow First Request

第一次呼叫通常會載入模型，比較慢。可用 `keep_alive` preload。

## Done Criteria

完成後，以下指令都應該成功：

在 `PC-A`：

```bash
curl "http://127.0.0.1:11434/api/tags"
ollama list
```

在 `PC-B`：

```bash
curl "http://${OLLAMA_SERVER_IP}:11434/api/tags"
ros2 run task_executor generate_skill_plan.py \
  "把藍色方塊疊到綠色方塊上" \
  --provider ollama \
  --model "${OLLAMA_MODEL}" \
  --ollama-url "http://${OLLAMA_SERVER_IP}:11434" \
  --ollama-num-ctx 16384
```
