#!/usr/bin/env python3

import argparse
import cgi
import json
import os
import signal
import subprocess
import tempfile
import threading
import time
import uuid
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import yaml
from ament_index_python.packages import get_package_share_directory


HTML = """<!doctype html>
<html lang="zh-Hant">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>機器人任務規劃器</title>
  <style>
    :root {
      color-scheme: light;
      --bg: #f3f5f7;
      --panel: #ffffff;
      --ink: #172026;
      --muted: #5f6f78;
      --line: #d8e0e4;
      --accent: #0f766e;
      --accent-dark: #115e59;
      --danger: #b42318;
      --danger-bg: #fff0ed;
      --ok: #147a3d;
      --ok-bg: #ecfdf3;
      --warn: #9a6700;
      --warn-bg: #fff8db;
      --run: #1d4ed8;
      --run-bg: #eff6ff;
      --code: #101820;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      background: var(--bg);
      color: var(--ink);
      font-family: system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      letter-spacing: 0;
    }
    header {
      min-height: 56px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding: 0 20px;
      border-bottom: 1px solid var(--line);
      background: var(--panel);
    }
    h1 {
      margin: 0;
      font-size: 18px;
      font-weight: 700;
    }
    main {
      display: grid;
      grid-template-columns: minmax(320px, 390px) minmax(520px, 1fr);
      gap: 16px;
      padding: 16px;
      height: calc(100vh - 56px);
      min-height: 640px;
    }
    section {
      min-width: 0;
      background: var(--panel);
      border: 1px solid var(--line);
      border-radius: 8px;
      padding: 14px;
    }
    .control-panel {
      overflow: auto;
      min-height: 0;
    }
    .control-panel > * {
      flex-shrink: 0;
    }
    .workspace {
      overflow: auto;
      min-height: 0;
    }
    .stack {
      display: flex;
      flex-direction: column;
      gap: 12px;
      min-height: 0;
    }
    .row {
      display: flex;
      gap: 8px;
      align-items: center;
      flex-wrap: wrap;
    }
    label {
      display: block;
      font-size: 13px;
      font-weight: 650;
      color: var(--muted);
      margin-bottom: 6px;
    }
    textarea, input, select {
      width: 100%;
      border: 1px solid var(--line);
      border-radius: 6px;
      padding: 10px 11px;
      font: inherit;
      background: #fff;
      color: var(--ink);
    }
    textarea {
      min-height: 86px;
      resize: vertical;
      line-height: 1.45;
    }
    textarea#plan {
      min-height: 150px;
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      font-size: 12px;
    }
    button {
      height: 36px;
      border: 1px solid var(--line);
      border-radius: 6px;
      background: #fff;
      color: var(--ink);
      padding: 0 12px;
      font-weight: 650;
      cursor: pointer;
    }
    button.ghost {
      color: var(--muted);
    }
    button.primary {
      background: var(--accent);
      border-color: var(--accent);
      color: #fff;
    }
    button.primary:hover { background: var(--accent-dark); }
    button.recording {
      background: var(--danger);
      border-color: var(--danger);
      color: #fff;
    }
    button:disabled {
      opacity: 0.55;
      cursor: wait;
    }
    .status {
      min-height: 24px;
      color: var(--muted);
      font-size: 13px;
    }
    .status.error { color: var(--danger); }
    pre {
      margin: 0;
      min-height: 120px;
      max-height: 260px;
      overflow: auto;
      border-radius: 6px;
      padding: 12px;
      background: var(--code);
      color: #e8f1f2;
      font-size: 12px;
      line-height: 1.45;
      white-space: pre-wrap;
      word-break: break-word;
    }
    .grid-two, .model-grid {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 12px;
    }
    .grid-two > *, .model-grid > *, .voice-grid > * {
      min-width: 0;
    }
    .toolbar {
      display: flex;
      gap: 8px;
      flex-wrap: wrap;
      align-items: center;
    }
    .settings-group {
      border: 1px solid var(--line);
      border-radius: 8px;
      background: #fbfcfd;
      overflow: hidden;
      flex-shrink: 0;
    }
    .settings-group summary {
      min-height: 38px;
      display: flex;
      align-items: center;
      padding: 0 10px;
      color: var(--ink);
      font-size: 13px;
      font-weight: 800;
      cursor: pointer;
      user-select: none;
    }
    .settings-body {
      display: grid;
      gap: 10px;
      max-height: min(360px, calc(100vh - 220px));
      overflow: auto;
      padding: 0 10px 10px;
    }
    .voice-grid {
      display: grid;
      grid-template-columns: minmax(0, 1fr) auto;
      gap: 8px;
      align-items: end;
    }
    .voice-grid button {
      min-width: 92px;
      white-space: nowrap;
    }
    .transcript {
      min-height: 42px;
      border: 1px solid var(--line);
      border-radius: 6px;
      background: #fff;
      padding: 9px 10px;
      color: var(--ink);
      font-size: 14px;
      line-height: 1.4;
      overflow-wrap: anywhere;
    }
    .plan-header {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
    }
    .plan-title {
      min-width: 0;
    }
    .plan-title h2 {
      margin: 0;
      font-size: 17px;
      line-height: 1.25;
    }
    .plan-meta {
      margin-top: 3px;
      color: var(--muted);
      font-size: 12px;
    }
    .dialog-panel {
      border: 1px solid var(--line);
      border-radius: 8px;
      background: #fbfcfd;
      padding: 10px;
      display: grid;
      gap: 8px;
    }
    .dialog-bubble {
      min-height: 44px;
      border-radius: 8px;
      background: #fff;
      border: 1px solid var(--line);
      padding: 10px 12px;
      font-size: 14px;
      line-height: 1.45;
      overflow-wrap: anywhere;
      color: var(--ink);
    }
    .step-grid {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
      gap: 10px;
    }
    .step-card {
      border: 1px solid var(--line);
      border-radius: 8px;
      background: #fff;
      padding: 10px;
      min-height: 122px;
      display: flex;
      flex-direction: column;
      gap: 8px;
    }
    .step-card.ok {
      border-color: #9bd4af;
      background: var(--ok-bg);
    }
    .step-card.failed {
      border-color: #ffb4a8;
      background: var(--danger-bg);
    }
    .step-card.running {
      border-color: #9bbcff;
      background: var(--run-bg);
    }
    .step-card.pending {
      background: #fbfcfd;
    }
    .step-card.dirty {
      border-color: #f6c76f;
      background: var(--warn-bg);
    }
    .step-top {
      display: flex;
      justify-content: space-between;
      gap: 8px;
      align-items: center;
    }
    .step-controls {
      display: flex;
      gap: 6px;
      align-items: center;
      flex-wrap: nowrap;
    }
    .icon-btn {
      width: 30px;
      height: 30px;
      padding: 0;
      display: inline-grid;
      place-items: center;
      font-size: 15px;
      line-height: 1;
    }
    .icon-btn.danger {
      color: var(--danger);
      border-color: #ffb4a8;
      background: var(--danger-bg);
    }
    .step-fields {
      display: grid;
      gap: 8px;
    }
    .step-field-label {
      margin: 0;
      font-size: 11px;
      letter-spacing: 0;
    }
    .skill-input {
      height: 34px;
      padding: 7px 9px;
      font-size: 13px;
      font-weight: 650;
    }
    textarea.args-input {
      min-height: 78px;
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      font-size: 12px;
      line-height: 1.4;
      resize: vertical;
    }
    .step-card.invalid {
      border-color: #ffb4a8;
      background: var(--danger-bg);
    }
    .step-name {
      font-weight: 750;
      overflow-wrap: anywhere;
    }
    .badge {
      border-radius: 999px;
      border: 1px solid var(--line);
      padding: 3px 8px;
      font-size: 12px;
      line-height: 1;
      white-space: nowrap;
      background: #fff;
      color: var(--muted);
    }
    .badge.ok {
      border-color: #9bd4af;
      color: var(--ok);
    }
    .badge.failed {
      border-color: #ffb4a8;
      color: var(--danger);
    }
    .badge.running {
      border-color: #9bbcff;
      color: var(--run);
    }
    .step-args {
      margin: 0;
      min-height: 42px;
      max-height: none;
      background: #172026;
      color: #eef5f4;
      font-size: 11px;
      padding: 8px;
    }
    .step-error {
      color: var(--danger);
      font-size: 12px;
      line-height: 1.35;
      overflow-wrap: anywhere;
    }
    .flow-workbench {
      display: grid;
      grid-template-columns: 190px minmax(360px, 1fr) minmax(260px, 320px);
      gap: 12px;
      height: clamp(520px, calc(100vh - 330px), 760px);
      min-height: 0;
      overflow: hidden;
    }
    .skill-palette, .node-inspector, .flow-panel {
      min-width: 0;
      min-height: 0;
      border: 1px solid var(--line);
      border-radius: 8px;
      background: #fbfcfd;
      padding: 10px;
      overflow: hidden;
    }
    .skill-palette {
      display: grid;
      grid-template-rows: auto minmax(0, 1fr);
      gap: 8px;
    }
    .node-inspector {
      overflow: auto;
    }
    .skill-list {
      display: grid;
      gap: 10px;
      min-height: 0;
      overflow: auto;
      padding-right: 4px;
    }
    .skill-group {
      display: grid;
      gap: 6px;
    }
    .skill-group-title {
      display: inline-flex;
      align-items: center;
      width: fit-content;
      min-height: 22px;
      border: 1px solid var(--line);
      border-radius: 999px;
      background: #eef7f6;
      color: var(--accent-dark);
      padding: 2px 8px;
      font-size: 11px;
      font-weight: 800;
      text-transform: uppercase;
    }
    .skill-chip {
      border: 1px solid var(--line);
      border-radius: 6px;
      background: #fff;
      padding: 8px 9px;
      cursor: grab;
      font-size: 13px;
      font-weight: 700;
      overflow-wrap: anywhere;
    }
    .skill-chip:active { cursor: grabbing; }
    .flow-panel {
      display: grid;
      grid-template-rows: auto minmax(0, 1fr);
      gap: 8px;
      overflow: hidden;
    }
    .flow-hint {
      color: var(--muted);
      font-size: 12px;
      line-height: 1.35;
    }
    .flow-canvas {
      position: relative;
      min-height: 0;
      height: 100%;
      overflow: auto;
      border: 1px solid var(--line);
      border-radius: 8px;
      background:
        linear-gradient(#eef3f5 1px, transparent 1px),
        linear-gradient(90deg, #eef3f5 1px, transparent 1px),
        #fff;
      background-size: 24px 24px;
    }
    .flow-content {
      position: relative;
      width: 100%;
      min-width: 560px;
      min-height: 760px;
    }
    .flow-lines {
      position: absolute;
      inset: 0;
      width: 100%;
      height: 100%;
      pointer-events: none;
      overflow: visible;
    }
    .flow-node {
      position: absolute;
      width: 210px;
      min-height: 92px;
      border: 1px solid var(--line);
      border-radius: 8px;
      background: #fff;
      padding: 9px;
      box-shadow: 0 8px 20px rgba(23, 32, 38, 0.08);
      cursor: grab;
      user-select: none;
    }
    .flow-node.selected {
      border-color: var(--accent);
      box-shadow: 0 0 0 3px rgba(15, 118, 110, 0.15), 0 8px 20px rgba(23, 32, 38, 0.08);
    }
    .flow-node.running { background: var(--run-bg); border-color: #9bbcff; }
    .flow-node.ok { background: var(--ok-bg); border-color: #9bd4af; }
    .flow-node.failed { background: var(--danger-bg); border-color: #ffb4a8; }
    .flow-node.dirty { background: var(--warn-bg); border-color: #f6c76f; }
    .flow-node:active { cursor: grabbing; }
    .node-step {
      display: flex;
      justify-content: space-between;
      gap: 8px;
      align-items: center;
      font-size: 12px;
      color: var(--muted);
      margin-bottom: 5px;
    }
    .node-skill {
      font-weight: 800;
      font-size: 14px;
      overflow-wrap: anywhere;
    }
    .node-args {
      margin-top: 6px;
      color: var(--muted);
      font-size: 12px;
      line-height: 1.35;
      max-height: 34px;
      overflow: hidden;
    }
    .node-actions {
      display: flex;
      gap: 6px;
      margin-top: 8px;
    }
    .node-actions button {
      width: 28px;
      height: 28px;
      padding: 0;
    }
    .inspector-empty {
      min-height: 180px;
      display: grid;
      place-items: center;
      color: var(--muted);
      text-align: center;
      padding: 14px;
      border: 1px dashed var(--line);
      border-radius: 8px;
      background: #fff;
    }
    .inspector-body {
      display: grid;
      gap: 10px;
    }
    .skill-description, .field-help, .field-note {
      color: var(--muted);
      font-size: 12px;
      line-height: 1.35;
    }
    .field-note {
      color: var(--warn);
    }
    .field-row {
      display: grid;
      gap: 5px;
    }
    .field-title {
      display: flex;
      justify-content: space-between;
      gap: 8px;
      color: var(--muted);
      font-size: 12px;
      font-weight: 700;
    }
    .field-title b {
      color: var(--danger);
      font-weight: 800;
    }
    textarea.param-json {
      min-height: 64px;
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      font-size: 12px;
    }
    .examples {
      display: flex;
      flex-wrap: wrap;
      gap: 5px;
    }
    .example-pill {
      min-height: 24px;
      height: auto;
      padding: 2px 7px;
      font-size: 11px;
      color: var(--muted);
    }
    .log-panel {
      position: sticky;
      bottom: 0;
      border-top: 1px solid var(--line);
      background: var(--panel);
      padding-top: 12px;
    }
    #log {
      min-height: 190px;
      max-height: 190px;
    }
    .empty {
      min-height: 260px;
      border: 1px dashed var(--line);
      border-radius: 8px;
      display: grid;
      place-items: center;
      color: var(--muted);
      text-align: center;
      padding: 20px;
    }
    @media (max-width: 920px) {
      main {
        grid-template-columns: 1fr;
        height: auto;
      }
      .grid-two, .model-grid { grid-template-columns: 1fr; }
      .flow-workbench { grid-template-columns: 1fr; }
      .voice-grid { grid-template-columns: 1fr; }
      .log-panel { position: static; }
    }
  </style>
</head>
<body>
  <header>
    <h1>機器人任務規劃器</h1>
    <div id="status" class="status">閒置</div>
  </header>
  <main>
    <section class="stack control-panel">
      <div>
        <label for="command">任務</label>
        <textarea id="command">把藍色方塊疊到綠色方塊上</textarea>
      </div>
      <details class="settings-group">
        <summary>語音轉文字</summary>
        <div class="settings-body">
          <div class="voice-grid">
            <div>
              <label for="sttModel">語音模型</label>
              <select id="sttModel">
                <option value="tiny" selected>tiny</option>
                <option value="base">base</option>
                <option value="small">small</option>
                <option value="medium">medium</option>
              </select>
            </div>
            <button id="recordBtn">錄音</button>
          </div>
          <div class="toolbar">
            <button id="stopBtn" disabled>停止</button>
            <button id="useTranscriptBtn">套用文字</button>
          </div>
          <div id="transcript" class="transcript"></div>
        </div>
      </details>
      <details class="settings-group">
        <summary>文字轉語音</summary>
        <div class="settings-body">
          <label class="row">
            <input id="ttsEnabled" type="checkbox" checked style="width: auto;">
            自動朗讀助理回覆
          </label>
          <div>
            <label for="ttsVoice">發音語音</label>
            <select id="ttsVoice"></select>
          </div>
          <div class="grid-two">
            <div>
              <label for="ttsRate">語速</label>
              <input id="ttsRate" type="range" min="0.6" max="1.4" step="0.05" value="1">
            </div>
            <div>
              <label for="ttsVolume">音量</label>
              <input id="ttsVolume" type="range" min="0" max="1" step="0.05" value="1">
            </div>
          </div>
          <div class="toolbar">
            <button id="ttsReplayBtn">重播回覆</button>
            <button id="ttsStopBtn">停止朗讀</button>
          </div>
          <div id="ttsStatus" class="transcript">優先使用 Google 國語（臺灣）。</div>
        </div>
      </details>
      <details class="settings-group">
        <summary>LLM 規劃器</summary>
        <div class="settings-body">
          <div class="model-grid">
            <div>
              <label for="provider">服務來源</label>
              <select id="provider">
                <option value="ollama" selected>Ollama</option>
                <option value="remote_ollama">Remote Ollama API</option>
                <option value="openai">OpenAI API</option>
                <option value="gemini">Gemini API</option>
              </select>
            </div>
            <div>
              <label for="modelPreset">模型預設</label>
              <select id="modelPreset"></select>
            </div>
            <div>
              <label for="model">自訂模型</label>
              <input id="model" placeholder="模型 tag 或 API model">
            </div>
            <div>
              <label for="planTimeout">規劃逾時（秒）</label>
              <input id="planTimeout" type="number" min="30" max="7200" step="30" value="1200">
            </div>
            <div>
              <label for="numPredict">最大輸出 token</label>
              <input id="numPredict" type="number" min="512" max="32768" step="512" value="4096">
            </div>
            <div>
              <label for="ollamaNumCtx">Ollama context token</label>
              <input id="ollamaNumCtx" type="number" min="4096" max="65536" step="1024" value="16384">
            </div>
            <div>
              <label for="ollamaUrl">Ollama API URL</label>
              <input id="ollamaUrl" placeholder="http://192.168.1.50:11434">
            </div>
          </div>
        </div>
      </details>
      <div class="toolbar">
        <button id="worldBtn">更新場景</button>
        <button id="promptBtn">查看提示詞</button>
        <button id="generateBtn" class="primary">產生計畫</button>
      </div>
      <div class="toolbar">
        <button id="validateBtn">驗證</button>
        <button id="executeBtn" class="primary">執行</button>
        <button id="stopExecutionBtn" class="danger" disabled>停止任務</button>
        <button id="clearBtn" class="ghost">清除紀錄</button>
      </div>
      <div>
        <label for="plan">計畫 JSON</label>
        <textarea id="plan"></textarea>
      </div>
      <div>
        <label>場景狀態</label>
        <pre id="world">{}</pre>
      </div>
    </section>
    <section class="stack workspace">
      <div class="plan-header">
        <div class="plan-title">
          <h2 id="planName">產生的計畫</h2>
          <div id="planMeta" class="plan-meta">尚未產生計畫</div>
        </div>
        <div class="toolbar">
          <button id="clearCanvasBtn" class="ghost">清除畫布</button>
          <span id="planState" class="badge">閒置</span>
        </div>
      </div>
      <div class="dialog-panel">
        <label>助理回覆</label>
        <div id="assistantMessage" class="dialog-bubble">等待產生計畫。</div>
      </div>
      <div class="flow-workbench">
        <aside class="skill-palette">
          <label>原子技能</label>
          <div id="skillPalette" class="skill-list"></div>
        </aside>
        <div class="flow-panel">
          <div class="flow-hint">將 skill 拖曳到畫布中。拖曳節點可調整單一路徑的執行順序；選取節點可編輯參數。</div>
          <div id="flowCanvas" class="flow-canvas">
            <div id="flowContent" class="flow-content">
              <svg id="flowLines" class="flow-lines"></svg>
            </div>
          </div>
        </div>
        <aside class="node-inspector">
          <label>節點參數</label>
          <div id="nodeInspector" class="inspector-empty">選取 skill 節點後可編輯參數。</div>
        </aside>
      </div>
      <div class="log-panel stack">
        <label>紀錄</label>
        <pre id="log"></pre>
      </div>
    </section>
  </main>
  <script>
    const $ = (id) => document.getElementById(id);
    const status = $("status");
    const modelOptions = {
      ollama: ["qwen3.5:27b-q4_K_M", "gemma4:latest"],
      remote_ollama: ["qwen3.5:27b-q4_K_M", "gemma4:latest"],
      openai: ["gpt-5.2", "gpt-5.1", "gpt-4.1"],
      gemini: ["gemini-2.5-flash", "gemini-2.5-pro", "gemini-2.0-flash"]
    };
    const availableSkills = [
      "attach_object",
      "close_gripper",
      "detach_object",
      "move",
      "move_cartesian_path",
      "observe_scene",
      "open_gripper",
      "verify_relation"
    ];
    let currentPlan = null;
    let stepStates = [];
    let skillRegistry = {};
    let worldStateCache = {};
    let selectedStepId = null;
    let flowPositions = {};
    let stepIdentityMap = new Map();
    let draggingNode = null;
    let mediaRecorder = null;
    let audioChunks = [];
    let latestTranscript = "";
    let ttsVoices = [];
    let lastSpokenAssistantMessage = "";
    let currentExecutionJobId = null;
    let executionStopRequested = false;

    function appendLog(title, payload=null) {
      const now = new Date().toLocaleTimeString();
      const lines = [`[${now}] ${title}`];
      if (payload !== null && payload !== undefined && payload !== "") {
        lines.push(typeof payload === "string" ? payload : pretty(payload));
      }
      $("log").textContent = `${lines.join("\\n")}\\n\\n${$("log").textContent}`.trim();
    }

    function setPlanBadge(text, kind="") {
      $("planState").textContent = text;
      $("planState").className = `badge ${kind}`.trim();
    }

    function trStatus(text) {
      return {
        idle: "閒置",
        done: "完成",
        failed: "失敗",
        pending: "待執行",
        running: "執行中",
        ok: "完成",
        generated: "已產生",
        "generate failed": "產生失敗",
        generating: "產生中",
        valid: "有效",
        invalid: "無效",
        edited: "已編輯",
        executed: "已執行",
        "execute failed": "執行失敗",
        executing: "執行中",
        "invalid args": "參數無效"
      }[text] || text;
    }

    function categoryLabel(category) {
      return {
        sensing: "感測",
        motion: "移動",
        manipulation: "夾爪",
        simulation_adapter: "模擬",
        verification: "驗證",
        atomic: "技能"
      }[category] || category;
    }

    function localizedSkillDescription(skill, fallback="") {
      return {
        observe_scene: "讀取目前桌面場景狀態。",
        move: "使用 IK 與 MoveIt 將 gripper_tcp 移動到物件、區域、姿態或 ready pose。",
        move_cartesian_path: "沿短距離 Cartesian path 移動 gripper_tcp，適合接近、下探、退離或相對移動。",
        open_gripper: "打開 Robotiq 2F-85 夾爪。",
        close_gripper: "關閉 Robotiq 2F-85 夾爪。",
        attach_object: "在 Gazebo 中將物件附著到 gripper_tcp，模擬已抓取狀態。",
        detach_object: "在 Gazebo 中解除目前附著的物件。",
        verify_relation: "從 Gazebo ground-truth pose 驗證物件間的空間關係。"
      }[skill] || fallback || "無可用說明。";
    }

    function localizedParamDescription(name, fallback="") {
      return {
        target_type: "目標指定方式。",
        object: "場景中的物件名稱。",
        region: "桌面上的命名區域。",
        pose: "世界座標系下的 TCP pose，包含 x、y、z，可選 orientation。",
        delta: "TCP 相對移動量，單位為公尺。",
        z_offset: "相對目標物件的垂直高度偏移，單位為公尺。",
        tcp_z: "世界座標系下的 TCP z 高度，單位為公尺。",
        orientation: "TCP 目標姿態。可用 quaternion x/y/z/w 或 qx/qy/qz/qw，也可用 ABC/RPY：a/b/c、roll/pitch/yaw、a_deg/b_deg/c_deg 或 roll_deg/pitch_deg/yaw_deg。",
        orientation_source: "姿態來源。current 保留目前 TCP 姿態；object 使用目標物件姿態。",
        position_tolerance: "允許的位置誤差，單位為公尺。",
        position: "夾爪位置命令，較小通常代表夾得更緊。",
        relation: "要驗證的空間關係。",
        object_a: "空間關係中的第一個物件。",
        object_b: "空間關係中的第二個物件。"
      }[name] || fallback;
    }

    function localizedSafetyNote(note) {
      if (!note) return "";
      if (note.includes("0.04")) return "安全限制：結果 TCP z 必須 >= 0.04 m。";
      return note;
    }

    function ttsSupported() {
      return "speechSynthesis" in window && "SpeechSynthesisUtterance" in window;
    }

    function voiceScore(voice) {
      const name = voice.name || "";
      const lang = voice.lang || "";
      let score = 0;
      if (name === "Google 國語（臺灣）") score += 100;
      if (name === "Google 國語（台灣）") score += 95;
      if (name.includes("Google") && name.includes("國語") && (name.includes("臺灣") || name.includes("台灣"))) score += 90;
      if (lang.toLowerCase() === "zh-tw") score += 50;
      if (name.includes("Google") && lang.toLowerCase().startsWith("zh")) score += 20;
      if (lang.toLowerCase().startsWith("zh")) score += 10;
      return score;
    }

    function preferredTTSVoice() {
      return [...ttsVoices].sort((a, b) => voiceScore(b) - voiceScore(a))[0] || null;
    }

    function loadTTSVoices() {
      if (!ttsSupported()) {
        $("ttsEnabled").checked = false;
        $("ttsEnabled").disabled = true;
        $("ttsVoice").disabled = true;
        $("ttsReplayBtn").disabled = true;
        $("ttsStopBtn").disabled = true;
        $("ttsStatus").textContent = "此瀏覽器不支援 SpeechSynthesis TTS。";
        return;
      }
      const previous = $("ttsVoice").value;
      ttsVoices = window.speechSynthesis.getVoices();
      $("ttsVoice").innerHTML = "";
      for (const voice of ttsVoices) {
        const option = document.createElement("option");
        option.value = voice.voiceURI;
        option.textContent = `${voice.name} (${voice.lang})`;
        $("ttsVoice").appendChild(option);
      }
      const preferred = preferredTTSVoice();
      if (previous && ttsVoices.some((voice) => voice.voiceURI === previous)) {
        $("ttsVoice").value = previous;
      } else if (preferred) {
        $("ttsVoice").value = preferred.voiceURI;
      }
      if (preferred) {
        $("ttsStatus").textContent = voiceScore(preferred) >= 90
          ? `已選用 ${preferred.name}。`
          : `未找到 Google 國語（臺灣），已改用 ${preferred.name}。`;
      } else {
        $("ttsStatus").textContent = "尚未載入可用語音。";
      }
    }

    function selectedTTSVoice() {
      const voiceUri = $("ttsVoice").value;
      return ttsVoices.find((voice) => voice.voiceURI === voiceUri) || preferredTTSVoice();
    }

    function currentAssistantMessage() {
      return ($("assistantMessage").textContent || "").trim();
    }

    function speakAssistantMessage(text, force=false) {
      const message = (text || "").trim();
      if (!message || !ttsSupported() || !$("ttsEnabled").checked) return;
      if (!force && message === lastSpokenAssistantMessage) return;
      window.speechSynthesis.cancel();
      const utterance = new SpeechSynthesisUtterance(message);
      const voice = selectedTTSVoice();
      if (voice) utterance.voice = voice;
      utterance.lang = voice?.lang || "zh-TW";
      utterance.rate = Number.parseFloat($("ttsRate").value) || 1;
      utterance.volume = Number.parseFloat($("ttsVolume").value);
      utterance.onstart = () => {
        $("ttsStatus").textContent = `朗讀中：${voice?.name || "瀏覽器預設語音"}`;
      };
      utterance.onend = () => {
        $("ttsStatus").textContent = "朗讀完成。";
      };
      utterance.onerror = (event) => {
        $("ttsStatus").textContent = `朗讀失敗：${event.error || "unknown error"}`;
        appendLog("TTS 朗讀失敗", event.error || event);
      };
      lastSpokenAssistantMessage = message;
      window.speechSynthesis.speak(utterance);
    }

    function refreshModels() {
      const provider = $("provider").value;
      const current = $("model").value;
      $("modelPreset").innerHTML = "";
      for (const model of modelOptions[provider]) {
        const option = document.createElement("option");
        option.value = model;
        option.textContent = model;
        $("modelPreset").appendChild(option);
      }
      if (modelOptions[provider].includes(current)) {
        $("modelPreset").value = current;
      } else {
        $("modelPreset").value = modelOptions[provider][0];
      }
      if (!current || modelOptions[provider].includes(current)) {
        $("model").value = $("modelPreset").value;
      }
      refreshProviderFields();
    }

    function refreshProviderFields() {
      const provider = $("provider").value;
      const usesOllama = provider === "ollama" || provider === "remote_ollama";
      $("ollamaNumCtx").disabled = !usesOllama;
      $("ollamaUrl").disabled = !usesOllama;
      $("ollamaUrl").placeholder = provider === "remote_ollama"
        ? "http://<PC-A-IP>:11434"
        : "http://localhost:11434 或留空使用預設";
    }

    function selectedModel() {
      return $("model").value.trim() || $("modelPreset").value;
    }

    function planTimeoutSec() {
      const timeout = Number.parseInt($("planTimeout").value, 10);
      if (!Number.isFinite(timeout) || timeout < 30) return 1200;
      return Math.min(timeout, 7200);
    }

    function numPredict() {
      const tokens = Number.parseInt($("numPredict").value, 10);
      if (!Number.isFinite(tokens) || tokens < 512) return 4096;
      return Math.min(tokens, 32768);
    }

    function ollamaNumCtx() {
      const tokens = Number.parseInt($("ollamaNumCtx").value, 10);
      if (!Number.isFinite(tokens) || tokens < 4096) return 16384;
      return Math.min(tokens, 65536);
    }

    function ollamaUrl() {
      return $("ollamaUrl").value.trim();
    }

    function setBusy(text) {
      status.textContent = trStatus(text);
      status.className = "status";
      allButtons().forEach((button) => button.disabled = true);
    }

    function setDone(text, error=false) {
      status.textContent = trStatus(text);
      status.className = error ? "status error" : "status";
      allButtons().forEach((button) => button.disabled = false);
      if ($("stopExecutionBtn") && !currentExecutionJobId) {
        $("stopExecutionBtn").disabled = true;
      }
    }

    function pretty(value) {
      if (typeof value === "string") return value;
      return JSON.stringify(value, null, 2);
    }

    function allButtons() {
      return Array.from(document.querySelectorAll("button"));
    }

    function escapeHTML(value) {
      return String(value)
        .replaceAll("&", "&amp;")
        .replaceAll("<", "&lt;")
        .replaceAll(">", "&gt;")
        .replaceAll('"', "&quot;")
        .replaceAll("'", "&#39;");
    }

    function renderSkillOptions(selected) {
      const options = availableSkills.includes(selected) ? availableSkills : [selected, ...availableSkills].filter(Boolean);
      return options.map((skill) => {
        const isSelected = skill === selected ? " selected" : "";
        return `<option value="${escapeHTML(skill)}"${isSelected}>${escapeHTML(skill)}</option>`;
      }).join("");
    }

    function stepId(step) {
      if (!step) return "";
      if (!Object.prototype.hasOwnProperty.call(step, "_ui_id")) {
        const randomId = window.crypto && window.crypto.randomUUID ? window.crypto.randomUUID() : Math.random().toString(16).slice(2);
        Object.defineProperty(step, "_ui_id", {
          value: `node-${randomId}`,
          enumerable: false,
          writable: true
        });
      }
      return step._ui_id;
    }

    function stepSignature(step, index=null) {
      return JSON.stringify({
        index,
        skill: step?.skill || "",
        args: step?.args || {}
      });
    }

    function rebuildStepIdentityMap(plan=currentPlan) {
      stepIdentityMap = new Map();
      planSteps(plan).forEach((step, index) => {
        stepIdentityMap.set(stepSignature(step, index), stepId(step));
      });
    }

    function preserveStepIds(nextPlan, previousPlan=currentPlan) {
      const previousBySignature = new Map();
      planSteps(previousPlan).forEach((step, index) => {
        previousBySignature.set(stepSignature(step, index), stepId(step));
      });
      planSteps(nextPlan).forEach((step, index) => {
        const existingId = step._ui_id || previousBySignature.get(stepSignature(step, index)) || stepIdentityMap.get(stepSignature(step, index));
        if (!existingId) return;
        Object.defineProperty(step, "_ui_id", {
          value: existingId,
          enumerable: false,
          writable: true
        });
      });
    }

    function ensureStepIds(plan) {
      planSteps(plan).forEach((step, index) => {
        const id = stepId(step);
        if (!flowPositions[id]) {
          flowPositions[id] = defaultNodePosition(index);
        }
      });
    }

    function defaultNodePosition(index) {
      return {x: 72, y: 42 + index * 136};
    }

    function exportPlan(plan=currentPlan) {
      if (!plan) return null;
      return {
        task_id: plan.task_id || "manual_plan",
        user_command: plan.user_command || $("command").value,
        assistant_message: plan.assistant_message || "手動編輯計畫。",
        plan: planSteps(plan).map((step, index) => ({
          step: index + 1,
          skill: step.skill,
          args: step.args && typeof step.args === "object" && !Array.isArray(step.args) ? step.args : {}
        }))
      };
    }

    function argsSummary(args) {
      const entries = Object.entries(args || {});
      if (entries.length === 0) return "無參數";
      return entries.slice(0, 3).map(([key, value]) => {
        const text = typeof value === "object" ? JSON.stringify(value) : String(value);
        return `${key}: ${text}`;
      }).join(" | ");
    }

    function skillDescription(skillId) {
      return localizedSkillDescription(skillId, skillRegistry[skillId]?.description);
    }

    function worldObjectNames() {
      const objects = worldStateCache.objects || {};
      const names = Array.isArray(objects) ? objects : Object.keys(objects);
      return names.length ? names : ["blue_block", "red_block", "green_block"];
    }

    function defaultArgsForSkill(skillId) {
      const schema = skillRegistry[skillId] || {};
      const params = schema.parameters || {};
      const args = {};
      for (const [name, spec] of Object.entries(params)) {
        if (!spec.required && name !== "position") continue;
        if (spec.default !== undefined) {
          args[name] = spec.default;
        } else if (spec.enum && spec.enum.length) {
          args[name] = spec.enum[0];
        } else if (spec.type === "number") {
          args[name] = name === "position" ? 0.3 : 0;
        } else if (spec.type === "object") {
          args[name] = {};
        } else {
          args[name] = "";
        }
      }
      if (skillId === "close_gripper" && args.position === undefined) args.position = 0.3;
      return args;
    }

    async function api(path, body=null, allowError=false) {
      const response = await fetch(path, {
        method: body ? "POST" : "GET",
        headers: body ? {"Content-Type": "application/json"} : {},
        body: body ? JSON.stringify(body) : null,
      });
      const data = await response.json();
      data.http_ok = response.ok;
      if (!response.ok && !allowError) throw data;
      return data;
    }

    async function uploadSTT(blob) {
      const data = new FormData();
      data.append("audio", blob, "command.webm");
      data.append("model", $("sttModel").value);
      data.append("language", "zh");
      const response = await fetch("/api/stt", {method: "POST", body: data});
      const payload = await response.json();
      payload.http_ok = response.ok;
      if (!response.ok) throw payload;
      return payload;
    }

    function sleep(ms) {
      return new Promise((resolve) => setTimeout(resolve, ms));
    }

    async function run(label, fn) {
      setBusy(label);
      appendLog(label);
      try {
        await fn();
        setDone("done");
      } catch (err) {
        appendLog("失敗", err);
        setDone("failed", true);
      }
    }

    function planSteps(plan) {
      return plan && Array.isArray(plan.plan) ? plan.plan : [];
    }

    function initializeStepStates(plan, state="pending") {
      return planSteps(plan).map((step) => ({
        step: step.step,
        skill: step.skill,
        state,
        message: ""
      }));
    }

    function statusText(state) {
      return {
        pending: "待執行",
        running: "執行中",
        ok: "完成",
        failed: "失敗"
      }[state] || state;
    }

    function normalizePlanSteps(plan) {
      if (!plan || !Array.isArray(plan.plan)) return plan;
      plan.plan = plan.plan.map((step, index) => {
        const uiId = step._ui_id;
        const normalized = {
          ...step,
          step: index + 1,
          args: step.args && typeof step.args === "object" && !Array.isArray(step.args) ? step.args : {}
        };
        if (uiId) {
          Object.defineProperty(normalized, "_ui_id", {
            value: uiId,
            enumerable: false,
            writable: true
          });
        }
        return normalized;
      });
      return plan;
    }

    function ensurePlan() {
      if (currentPlan && typeof currentPlan === "object") return currentPlan;
      const command = $("command").value;
      currentPlan = {
        task_id: "manual_plan",
        user_command: command,
        assistant_message: "手動編輯計畫。",
        plan: []
      };
      return currentPlan;
    }

    function syncPlanText(plan=currentPlan) {
      if (!plan) return;
      normalizePlanSteps(plan);
      ensureStepIds(plan);
      rebuildStepIdentityMap(plan);
      $("plan").value = pretty(exportPlan(plan));
      $("planName").textContent = plan.task_id || "產生的計畫";
      $("planMeta").textContent = `${planSteps(plan).length} 個 skill 步驟 | ${plan.user_command || $("command").value}`;
      $("assistantMessage").textContent = plan.assistant_message || "尚無助理回覆。";
    }

    function markPlanEdited() {
      setPlanBadge("已編輯", "running");
      stepStates = initializeStepStates(currentPlan);
    }

    function setStepValidation(index, message) {
      setPlanBadge(message ? "參數無效" : "已編輯", message ? "failed" : "running");
    }

    function renderPlan(plan, states=null) {
      preserveStepIds(plan, currentPlan);
      currentPlan = normalizePlanSteps(plan);
      stepStates = states || initializeStepStates(plan);
      syncPlanText(currentPlan);
      renderFlow();
      renderInspector();
    }

    function renderFlow() {
      const stateByStep = new Map(stepStates.map((item) => [item.step, item]));
      const content = $("flowContent");
      content.querySelectorAll(".flow-node, .empty").forEach((node) => node.remove());
      $("flowLines").innerHTML = "";
      const steps = planSteps(currentPlan);
      steps.forEach((step, index) => {
        const id = stepId(step);
        const pos = flowPositions[id] || defaultNodePosition(index);
        flowPositions[id] = pos;
        const state = stateByStep.get(step.step) || {state: "pending", message: ""};
        const node = document.createElement("article");
        node.className = `flow-node ${state.state || "pending"} ${id === selectedStepId ? "selected" : ""}`;
        node.dataset.stepId = id;
        node.style.left = `${pos.x}px`;
        node.style.top = `${pos.y}px`;
        node.innerHTML = `
          <div class="node-step">
            <span>Step ${escapeHTML(step.step)}</span>
              <span class="badge ${state.state || "pending"}">${statusText(state.state || "pending")}</span>
          </div>
          <div class="node-skill">${escapeHTML(step.skill || "unknown_skill")}</div>
          <div class="node-args">${escapeHTML(argsSummary(step.args || {}))}</div>
          <div class="node-actions">
            <button data-action="up" data-step-id="${id}" title="提前一步" aria-label="提前一步">↑</button>
            <button data-action="down" data-step-id="${id}" title="延後一步" aria-label="延後一步">↓</button>
            <button class="danger" data-action="delete" data-step-id="${id}" title="刪除" aria-label="刪除步驟">×</button>
          </div>
        `;
        content.appendChild(node);
      });
      resizeFlowContent();
      if (steps.length === 0) {
        const empty = document.createElement("div");
        empty.className = "empty";
        empty.textContent = "產生計畫，或將原子技能拖曳到這裡。";
        content.appendChild(empty);
      }
      requestAnimationFrame(drawFlowLines);
    }

    function resizeFlowContent() {
      const content = $("flowContent");
      const steps = planSteps(currentPlan);
      let maxX = 560;
      let maxY = 760;
      steps.forEach((step, index) => {
        const id = stepId(step);
        const pos = flowPositions[id] || defaultNodePosition(index);
        const node = content.querySelector(`[data-step-id="${id}"]`);
        const width = node?.offsetWidth || 210;
        const height = node?.offsetHeight || 100;
        maxX = Math.max(maxX, pos.x + width + 120);
        maxY = Math.max(maxY, pos.y + height + 120);
      });
      content.style.minWidth = `${maxX}px`;
      content.style.minHeight = `${maxY}px`;
    }

    function drawFlowLines() {
      const svg = $("flowLines");
      const content = $("flowContent");
      resizeFlowContent();
      const width = Math.max(content.scrollWidth, content.offsetWidth, 560);
      const height = Math.max(content.scrollHeight, content.offsetHeight, 760);
      svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
      svg.setAttribute("width", width);
      svg.setAttribute("height", height);
      svg.innerHTML = "";
      const steps = planSteps(currentPlan);
      for (let i = 0; i < steps.length - 1; i++) {
        const from = flowPositions[stepId(steps[i])] || defaultNodePosition(i);
        const to = flowPositions[stepId(steps[i + 1])] || defaultNodePosition(i + 1);
        const fromNode = content.querySelector(`[data-step-id="${stepId(steps[i])}"]`);
        const toNode = content.querySelector(`[data-step-id="${stepId(steps[i + 1])}"]`);
        const fromWidth = fromNode?.offsetWidth || 210;
        const fromHeight = fromNode?.offsetHeight || 100;
        const toHeight = toNode?.offsetHeight || 100;
        const x1 = from.x + fromWidth;
        const y1 = from.y + fromHeight / 2;
        const x2 = to.x;
        const y2 = to.y + toHeight / 2;
        const gap = Math.abs(x2 - x1);
        const mid = x2 >= x1 ? x1 + Math.max(40, gap / 2) : Math.max(x1, x2) + 80;
        const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
        path.setAttribute("d", `M ${x1} ${y1} C ${mid} ${y1}, ${mid} ${y2}, ${x2} ${y2}`);
        path.setAttribute("fill", "none");
        path.setAttribute("stroke", "#8aa4ad");
        path.setAttribute("stroke-width", "2");
        svg.appendChild(path);
      }
    }

    function renderInspector() {
      const inspector = $("nodeInspector");
      const step = selectedStep();
      if (!step) {
        inspector.className = "inspector-empty";
        inspector.textContent = "選取 skill 節點後可編輯參數。";
        return;
      }
      const schema = skillRegistry[step.skill] || {};
      inspector.className = "inspector-body";
      inspector.innerHTML = `
        <div>
          <label for="inspectorSkill">Skill 類型</label>
          <select id="inspectorSkill" data-inspector-field="skill">
            ${renderSkillOptions(step.skill || "")}
          </select>
        </div>
        <div class="skill-description">${escapeHTML(localizedSkillDescription(step.skill, schema.description))}</div>
        <div id="paramFields" class="inspector-body"></div>
        <div>
          <label for="rawArgs">原始參數 JSON</label>
          <textarea id="rawArgs" class="param-json" data-inspector-field="rawArgs">${escapeHTML(pretty(step.args || {}))}</textarea>
          <div class="field-help">進階編輯器。有效修改後，表單欄位與 JSON 會保持同步。</div>
        </div>
      `;
      renderParamFields(step, schema.parameters || {});
    }

    function selectedStep() {
      return planSteps(currentPlan).find((step) => stepId(step) === selectedStepId) || null;
    }

    function renderParamFields(step, params) {
      const container = $("paramFields");
      if (!container) return;
      container.innerHTML = "";
      const names = Object.keys(params);
      if (names.length === 0) {
        container.innerHTML = `<div class="inspector-empty">這個 skill 沒有參數。</div>`;
        return;
      }
      for (const name of names) {
        const spec = params[name] || {};
        const value = step.args ? step.args[name] : undefined;
        const row = document.createElement("div");
        row.className = "field-row";
        row.innerHTML = `
          <div class="field-title">
            <span>${escapeHTML(name)} ${spec.required ? "<b>*</b>" : ""}</span>
            <span>${escapeHTML(spec.type || "value")}</span>
          </div>
          ${renderParamInput(name, spec, value)}
          ${localizedParamDescription(name, spec.description) ? `<div class="field-help">${escapeHTML(localizedParamDescription(name, spec.description))}</div>` : ""}
          ${localizedSafetyNote(spec.safety_note) ? `<div class="field-note">${escapeHTML(localizedSafetyNote(spec.safety_note))}</div>` : ""}
          ${renderExamples(name, spec)}
        `;
        container.appendChild(row);
      }
    }

    function renderParamInput(name, spec, value) {
      const encoded = escapeHTML(value === undefined ? "" : (typeof value === "object" ? pretty(value) : value));
      const required = spec.required ? " data-required='true'" : "";
      const widget = spec.ui?.widget || (spec.enum ? "select" : spec.type);
      if (widget === "select") {
        const options = spec.enum || (spec.ui?.source === "world_state.objects" ? worldObjectNames() : []);
        return `<select data-param="${escapeHTML(name)}"${required}>
          <option value=""></option>
          ${options.map((option) => `<option value="${escapeHTML(option)}"${option === value ? " selected" : ""}>${escapeHTML(option)}</option>`).join("")}
        </select>`;
      }
      if (spec.ui?.source === "world_state.objects") {
        const listId = `objects-${name}`;
        return `<input list="${escapeHTML(listId)}" data-param="${escapeHTML(name)}" value="${encoded}"${required}>
          <datalist id="${escapeHTML(listId)}">${worldObjectNames().map((option) => `<option value="${escapeHTML(option)}"></option>`).join("")}</datalist>`;
      }
      if (spec.type === "number") {
        const step = spec.ui?.step || 0.01;
        return `<input type="number" step="${escapeHTML(step)}" data-param="${escapeHTML(name)}" value="${encoded}"${required}>`;
      }
      if (spec.type === "object") {
        return `<textarea class="param-json" data-param="${escapeHTML(name)}"${required}>${encoded}</textarea>`;
      }
      return `<input data-param="${escapeHTML(name)}" value="${encoded}"${required}>`;
    }

    function renderExamples(name, spec) {
      const examples = spec.examples || [];
      if (!examples.length) return "";
      return `<div class="examples">${examples.map((example) => {
        const text = typeof example === "object" ? JSON.stringify(example) : String(example);
        return `<button class="example-pill" data-example-param="${escapeHTML(name)}" data-example-value="${escapeHTML(text)}">${escapeHTML(text)}</button>`;
      }).join("")}</div>`;
    }

    function parseParamValue(input, spec) {
      const value = input.value;
      if (value === "" && !input.dataset.required) return undefined;
      if (spec.type === "number") {
        const number = Number.parseFloat(value);
        if (!Number.isFinite(number)) throw new Error(`${input.dataset.param} 必須是數字`);
        return number;
      }
      if (spec.type === "object") {
        const parsed = JSON.parse(value || "{}");
        if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
          throw new Error(`${input.dataset.param} 必須是 JSON object`);
        }
        return parsed;
      }
      return value;
    }

    function updateSelectedStep(mutator) {
      const step = selectedStep();
      if (!step) return;
      mutator(step);
      normalizePlanSteps(currentPlan);
      syncPlanText(currentPlan);
      markPlanEdited();
      renderFlow();
      renderInspector();
    }

    function parsePlanFromText() {
      const plan = normalizePlanSteps(JSON.parse($("plan").value));
      renderPlan(plan);
      return exportPlan(plan);
    }

    function addSkillStep(skillId, pos=null) {
      const plan = ensurePlan();
      const step = {
        step: plan.plan.length + 1,
        skill: skillId,
        args: defaultArgsForSkill(skillId)
      };
      plan.plan.push(step);
      const id = stepId(step);
      flowPositions[id] = pos || defaultNodePosition(plan.plan.length - 1);
      selectedStepId = id;
      normalizePlanSteps(plan);
      markPlanEdited();
      renderPlan(plan, stepStates);
    }

    function reorderPlanByPosition() {
      if (!currentPlan) return;
      currentPlan.plan.sort((a, b) => {
        const pa = flowPositions[stepId(a)] || {x: 0, y: 0};
        const pb = flowPositions[stepId(b)] || {x: 0, y: 0};
        return pa.y === pb.y ? pa.x - pb.x : pa.y - pb.y;
      });
      normalizePlanSteps(currentPlan);
      syncPlanText(currentPlan);
      markPlanEdited();
      renderFlow();
      renderInspector();
    }

    function moveStepById(id, direction) {
      const steps = planSteps(currentPlan);
      const index = steps.findIndex((step) => stepId(step) === id);
      if (index < 0) return;
      const next = index + direction;
      if (next < 0 || next >= steps.length) return;
      [steps[index], steps[next]] = [steps[next], steps[index]];
      normalizePlanSteps(currentPlan);
      markPlanEdited();
      renderPlan(currentPlan, stepStates);
    }

    function deleteStepById(id) {
      const steps = planSteps(currentPlan);
      const index = steps.findIndex((step) => stepId(step) === id);
      if (index < 0) return;
      steps.splice(index, 1);
      delete flowPositions[id];
      if (selectedStepId === id) selectedStepId = steps[0] ? stepId(steps[0]) : null;
      normalizePlanSteps(currentPlan);
      markPlanEdited();
      renderPlan(currentPlan, stepStates);
    }

    function clearCanvas() {
      const command = $("command").value;
      flowPositions = {};
      selectedStepId = null;
      stepIdentityMap = new Map();
      currentPlan = {
        task_id: "manual_plan",
        user_command: command,
        assistant_message: "已清除畫布，可從左側原子技能拖曳建立自定義任務。",
        plan: []
      };
      stepStates = [];
      renderPlan(currentPlan, stepStates);
      markPlanEdited();
      appendLog("已清除畫布");
    }

    function renderPalette() {
      const grouped = new Map();
      for (const skill of availableSkills) {
        const schema = skillRegistry[skill] || {};
        const category = schema.category || "atomic";
        if (!grouped.has(category)) grouped.set(category, []);
        grouped.get(category).push({skill, schema});
      }
      $("skillPalette").innerHTML = Array.from(grouped.entries()).map(([category, items]) => `
        <div class="skill-group">
          <div class="skill-group-title">${escapeHTML(categoryLabel(category))}</div>
          ${items.map(({skill, schema}) => `
            <div class="skill-chip" draggable="true" data-skill="${escapeHTML(skill)}" title="${escapeHTML(localizedSkillDescription(skill, schema.description))}">
              ${escapeHTML(skill)}
            </div>
          `).join("")}
        </div>
      `).join("");
    }

    async function loadSkillRegistry() {
      try {
        const data = await api("/api/skill_registry");
        skillRegistry = data.skills || {};
      } catch (err) {
        appendLog("skill registry 無法載入", err);
        skillRegistry = {};
      }
      renderPalette();
      renderInspector();
    }

    $("flowContent").addEventListener("click", (event) => {
      const button = event.target.closest("button[data-action]");
      if (button) {
        const id = button.dataset.stepId;
        if (button.dataset.action === "delete") deleteStepById(id);
        if (button.dataset.action === "up") moveStepById(id, -1);
        if (button.dataset.action === "down") moveStepById(id, 1);
        return;
      }
      const node = event.target.closest(".flow-node");
      if (!node) return;
      selectedStepId = node.dataset.stepId;
      renderFlow();
      renderInspector();
    });

    $("flowContent").addEventListener("pointerdown", (event) => {
      const node = event.target.closest(".flow-node");
      if (!node || event.target.closest("button")) return;
      event.preventDefault();
      const id = node.dataset.stepId;
      const pos = flowPositions[id] || {x: 0, y: 0};
      draggingNode = {
        id,
        startX: event.clientX,
        startY: event.clientY,
        x: pos.x,
        y: pos.y
      };
      selectedStepId = id;
      renderInspector();
      renderFlow();
    });

    document.addEventListener("pointermove", (event) => {
      if (!draggingNode) return;
      event.preventDefault();
      const x = Math.max(10, draggingNode.x + event.clientX - draggingNode.startX);
      const y = Math.max(10, draggingNode.y + event.clientY - draggingNode.startY);
      flowPositions[draggingNode.id] = {x, y};
      const node = $("flowContent").querySelector(`[data-step-id="${draggingNode.id}"]`);
      if (node) {
        node.style.left = `${x}px`;
        node.style.top = `${y}px`;
      }
      drawFlowLines();
    });

    document.addEventListener("pointerup", () => {
      if (!draggingNode) return;
      draggingNode = null;
      reorderPlanByPosition();
    });

    $("skillPalette").addEventListener("dragstart", (event) => {
      const chip = event.target.closest("[data-skill]");
      if (!chip) return;
      event.dataTransfer.setData("text/plain", chip.dataset.skill);
    });

    $("flowCanvas").addEventListener("dragover", (event) => event.preventDefault());

    $("flowCanvas").addEventListener("drop", (event) => {
      event.preventDefault();
      const skill = event.dataTransfer.getData("text/plain");
      if (!skill) return;
      const rect = $("flowContent").getBoundingClientRect();
      addSkillStep(skill, {
        x: Math.max(10, event.clientX - rect.left),
        y: Math.max(10, event.clientY - rect.top)
      });
    });

    $("nodeInspector").addEventListener("input", (event) => {
      const target = event.target;
      if (target.dataset.inspectorField === "rawArgs") {
        try {
          const args = JSON.parse(target.value || "{}");
          if (!args || typeof args !== "object" || Array.isArray(args)) throw new Error("args 必須是 JSON object");
          const step = selectedStep();
          if (!step) return;
          step.args = args;
          normalizePlanSteps(currentPlan);
          syncPlanText(currentPlan);
          markPlanEdited();
          renderFlow();
        } catch (err) {
          setPlanBadge(`參數無效：${err.message}`, "failed");
        }
        return;
      }
      if (!target.dataset.param) return;
      const step = selectedStep();
      if (!step) return;
      const spec = skillRegistry[step.skill]?.parameters?.[target.dataset.param] || {};
      try {
        const value = parseParamValue(target, spec);
        if (!step.args || typeof step.args !== "object") step.args = {};
        if (value === undefined) delete step.args[target.dataset.param];
        else step.args[target.dataset.param] = value;
        normalizePlanSteps(currentPlan);
        syncPlanText(currentPlan);
        markPlanEdited();
        renderFlow();
      } catch (err) {
        setPlanBadge(`${target.dataset.param} 無效：${err.message}`, "failed");
      }
    });

    $("nodeInspector").addEventListener("change", (event) => {
      const target = event.target;
      if (target.dataset.inspectorField === "skill") {
        updateSelectedStep((step) => {
          step.skill = target.value;
          step.args = defaultArgsForSkill(target.value);
        });
      }
    });

    $("nodeInspector").addEventListener("click", (event) => {
      const button = event.target.closest("[data-example-param]");
      if (!button) return;
      const param = button.dataset.exampleParam;
      const step = selectedStep();
      if (!step) return;
      const spec = skillRegistry[step.skill]?.parameters?.[param] || {};
      const valueText = button.dataset.exampleValue;
      let value = valueText;
      if (spec.type === "number") value = Number.parseFloat(valueText);
      if (spec.type === "object") value = JSON.parse(valueText);
      updateSelectedStep((selected) => {
        selected.args = selected.args || {};
        selected.args[param] = value;
      });
    });

    $("clearCanvasBtn").onclick = clearCanvas;

    $("worldBtn").onclick = () => run("讀取場景中", async () => {
      const data = await api("/api/world_state");
      worldStateCache = data.world_state || {};
      $("world").textContent = pretty(data.world_state);
      appendLog("場景狀態已更新", data.stderr || data.world_state);
      renderInspector();
    });

    $("promptBtn").onclick = () => run("建立提示詞中", async () => {
      const data = await api("/api/prompt", {
        command: $("command").value,
        provider: $("provider").value,
        model: selectedModel(),
        ollama_url: ollamaUrl()
      });
      appendLog("提示詞", data.prompt);
    });

    $("generateBtn").onclick = () => run("產生計畫中", async () => {
      setPlanBadge("產生中", "running");
      $("assistantMessage").textContent = "正在產生計畫...";
      const start = await api("/api/generate_plan_async", {
        command: $("command").value,
        provider: $("provider").value,
        model: selectedModel(),
        timeout_sec: planTimeoutSec(),
        num_predict: numPredict(),
        ollama_num_ctx: ollamaNumCtx(),
        ollama_url: ollamaUrl()
      });
      let lastLogLength = 0;
      while (true) {
        const job = await api(`/api/generation/${start.job_id}`, null, true);
        status.textContent = job.progress || "產生計畫中";
        if (job.log && job.log.length > lastLogLength) {
          appendLog("產生進度", job.log.slice(lastLogLength));
          lastLogLength = job.log.length;
        }
        if (job.done) {
          setPlanBadge(job.returncode === 0 ? "已產生" : "產生失敗", job.returncode === 0 ? "ok" : "failed");
          if (job.returncode !== 0 || !job.plan) throw job;
          renderPlan(job.plan, job.step_statuses);
          speakAssistantMessage(job.plan.assistant_message || currentAssistantMessage());
          appendLog(`已產生計畫（${planSteps(job.plan).length} 個步驟）`, job.stdout || job.plan);
          return;
        }
        await sleep(1000);
      }
    });

    $("validateBtn").onclick = () => run("驗證中", async () => {
      const plan = parsePlanFromText();
      const data = await api("/api/validate_plan", {plan}, true);
      renderPlan(currentPlan, data.step_statuses);
      setPlanBadge(data.returncode === 0 ? "有效" : "無效", data.returncode === 0 ? "ok" : "failed");
      appendLog("驗證結果", data.stdout || data.stderr || data);
      if (data.returncode !== 0) throw data;
    });

    $("executeBtn").onclick = () => run("執行中", async () => {
      const plan = parsePlanFromText();
      renderPlan(currentPlan, initializeStepStates(plan).map((state, index) => ({
        ...state,
        state: index === 0 ? "running" : "pending"
      })));
      setPlanBadge("執行中", "running");
      const start = await api("/api/execute_plan_async", {plan});
      currentExecutionJobId = start.job_id;
      executionStopRequested = false;
      $("stopExecutionBtn").disabled = false;
      let lastLogLength = 0;
      try {
        while (true) {
          const job = await api(`/api/execution/${start.job_id}`, null, true);
          if (!job.http_ok && !job.done) throw job;
          renderPlan(currentPlan, job.step_statuses);
          if (job.log && job.log.length > lastLogLength) {
            appendLog("執行進度", job.log.slice(lastLogLength));
            lastLogLength = job.log.length;
          }
          if (job.done) {
            const stopped = job.stopped || executionStopRequested;
            const ok = job.returncode === 0 && !stopped;
            setPlanBadge(ok ? "已執行" : (stopped ? "已停止" : "執行失敗"), ok ? "ok" : "failed");
            if (!ok) throw job;
            return;
          }
          await sleep(500);
        }
      } finally {
        $("stopExecutionBtn").disabled = true;
        currentExecutionJobId = null;
      }
    });

    $("stopExecutionBtn").onclick = async () => {
      if (!currentExecutionJobId) return;
      executionStopRequested = true;
      $("stopExecutionBtn").disabled = true;
      setPlanBadge("停止中", "running");
      try {
        const job = await api(`/api/execution/${currentExecutionJobId}/stop`, {}, true);
        appendLog("已送出停止任務", job.error || job.log || job);
      } catch (err) {
        appendLog("停止任務失敗", err);
        $("stopExecutionBtn").disabled = false;
      }
    };

    $("clearBtn").onclick = () => {
      $("log").textContent = "";
    };

    $("recordBtn").onclick = async () => {
      try {
        const stream = await navigator.mediaDevices.getUserMedia({audio: true});
        audioChunks = [];
        mediaRecorder = new MediaRecorder(stream);
        mediaRecorder.ondataavailable = (event) => {
          if (event.data.size > 0) audioChunks.push(event.data);
        };
        mediaRecorder.onstop = async () => {
          stream.getTracks().forEach((track) => track.stop());
          $("recordBtn").classList.remove("recording");
          $("recordBtn").disabled = false;
          $("stopBtn").disabled = true;
          const blob = new Blob(audioChunks, {type: "audio/webm"});
          await run("語音辨識中", async () => {
            const data = await uploadSTT(blob);
            latestTranscript = data.text || "";
            $("transcript").textContent = latestTranscript;
            appendLog("語音辨識結果", data);
          });
        };
        mediaRecorder.start();
        $("recordBtn").classList.add("recording");
        $("recordBtn").disabled = true;
        $("stopBtn").disabled = false;
        $("transcript").textContent = "錄音中...";
        appendLog("開始錄音");
      } catch (err) {
        appendLog("錄音失敗", err);
        setDone("failed", true);
      }
    };

    $("stopBtn").onclick = () => {
      if (mediaRecorder && mediaRecorder.state === "recording") {
        mediaRecorder.stop();
      }
    };

    $("useTranscriptBtn").onclick = () => {
      if (latestTranscript) {
        $("command").value = latestTranscript;
        appendLog("已將辨識文字套用到任務", latestTranscript);
      }
    };

    $("ttsReplayBtn").onclick = () => speakAssistantMessage(currentAssistantMessage(), true);

    $("ttsStopBtn").onclick = () => {
      if (!ttsSupported()) return;
      window.speechSynthesis.cancel();
      $("ttsStatus").textContent = "已停止朗讀。";
    };

    $("provider").onchange = () => {
      $("model").value = "";
      refreshModels();
      refreshProviderFields();
    };
    $("modelPreset").onchange = () => {
      $("model").value = $("modelPreset").value;
    };
    if (ttsSupported()) {
      window.speechSynthesis.onvoiceschanged = loadTTSVoices;
    }
    refreshModels();
    loadTTSVoices();
    renderPalette();
    renderPlan({task_id: "manual_plan", user_command: $("command").value, assistant_message: "等待產生計畫。", plan: []});
    loadSkillRegistry();
    setPlanBadge("閒置");
  </script>
</body>
</html>
"""


EXECUTION_JOBS = {}
EXECUTION_LOCK = threading.Lock()
GENERATION_JOBS = {}
GENERATION_LOCK = threading.Lock()
STT_MODELS = {}
STT_LOCK = threading.Lock()


class TaskUIHandler(BaseHTTPRequestHandler):
    server_version = "RobotTaskPlanner/0.1"

    def do_GET(self):
        if self.path == "/":
            self.send_html(HTML)
        elif self.path == "/api/skill_registry":
            self.handle_skill_registry()
        elif self.path == "/api/world_state":
            self.handle_world_state()
        elif self.path.startswith("/api/generation/"):
            self.handle_generation_status()
        elif self.path.startswith("/api/execution/"):
            self.handle_execution_status()
        else:
            self.send_json({"error": "not found"}, HTTPStatus.NOT_FOUND)

    def do_POST(self):
        try:
            if self.path == "/api/prompt":
                self.handle_prompt()
            elif self.path == "/api/generate_plan":
                self.handle_generate_plan()
            elif self.path == "/api/generate_plan_async":
                self.handle_generate_plan_async()
            elif self.path == "/api/validate_plan":
                self.handle_validate_plan()
            elif self.path == "/api/execute_plan":
                self.handle_execute_plan()
            elif self.path == "/api/execute_plan_async":
                self.handle_execute_plan_async()
            elif self.path.startswith("/api/execution/") and self.path.endswith("/stop"):
                self.handle_stop_execution()
            elif self.path == "/api/stt":
                self.handle_stt()
            else:
                self.send_json({"error": "not found"}, HTTPStatus.NOT_FOUND)
        except json.JSONDecodeError as exc:
            self.send_json({"error": f"invalid JSON request body: {exc}"}, HTTPStatus.BAD_REQUEST)

    def log_message(self, fmt, *args):
        print(f"{self.address_string()} - {fmt % args}")

    def read_body(self):
        length = int(self.headers.get("Content-Length", "0"))
        if length == 0:
            return {}
        return json.loads(self.rfile.read(length).decode("utf-8"))

    def send_html(self, html):
        data = html.encode("utf-8")
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def send_json(self, payload, status=HTTPStatus.OK):
        data = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def run_command(self, command, timeout=120):
        env = os.environ.copy()
        env.setdefault("ROS_LOG_DIR", "/tmp/ros_logs")
        try:
            result = subprocess.run(
                command,
                check=False,
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=timeout,
                env=env,
            )
        except subprocess.TimeoutExpired as exc:
            return {
                "returncode": 124,
                "stdout": exc.stdout or "",
                "stderr": f"command timed out after {timeout} seconds",
                "command": command,
            }
        return {
            "returncode": result.returncode,
            "stdout": result.stdout,
            "stderr": result.stderr,
            "command": command,
        }

    def handle_world_state(self):
        result = self.run_command(["ros2", "run", "ur5_gazebo", "print_world_state.py"], timeout=20)
        if result["returncode"] != 0:
            self.send_json(result, HTTPStatus.BAD_GATEWAY)
            return
        try:
            world_state = json.loads(result["stdout"])
        except json.JSONDecodeError as exc:
            self.send_json({"error": str(exc), **result}, HTTPStatus.BAD_GATEWAY)
            return
        self.send_json({"world_state": world_state, "stderr": result["stderr"]})

    def handle_skill_registry(self):
        try:
            registry = self.load_skill_registry()
        except (OSError, KeyError, yaml.YAMLError) as exc:
            self.send_json({"error": f"failed to load skill registry: {exc}"}, HTTPStatus.BAD_GATEWAY)
            return
        self.send_json({"skills": registry})

    def load_skill_registry(self):
        share = Path(get_package_share_directory("skill_library"))
        skills_dir = share / "config" / "skills"
        registry = {}
        for skill_path in sorted(skills_dir.glob("*.yaml")):
            with skill_path.open("r", encoding="utf-8") as stream:
                skill = yaml.safe_load(stream) or {}
            skill_id = skill["skill_id"]
            registry[skill_id] = {
                "skill_id": skill_id,
                "description": skill.get("description", ""),
                "category": skill.get("category", ""),
                "parameters": self.enrich_parameters(skill_id, skill.get("parameters") or {}),
                "preconditions": skill.get("preconditions") or [],
                "effects": skill.get("effects") or [],
                "failure_modes": skill.get("failure_modes") or [],
            }
        return registry

    def enrich_parameters(self, skill_id, parameters):
        defaults = {
            "target_type": {"description": "How the target is specified.", "widget": "select"},
            "object": {"description": "Object name from the observed scene.", "source": "world_state.objects"},
            "region": {"description": "Named tabletop region.", "widget": "select"},
            "pose": {"description": "World-frame TCP pose. Include x, y, z and optional orientation fields.", "widget": "object_xyz"},
            "delta": {"description": "Relative TCP motion in meters.", "widget": "object_xyz"},
            "z_offset": {"description": "Vertical offset from the target object, in meters.", "step": 0.005, "safety_note": "Keep resulting TCP z >= 0.04 m."},
            "tcp_z": {"description": "World-frame TCP z height in meters.", "step": 0.005, "safety_note": "Must be >= 0.04 m."},
            "orientation": {"description": "Target TCP orientation as quaternion or ABC/RPY Euler fields.", "widget": "object_json"},
            "orientation_source": {"description": "Use current TCP orientation or object target orientation.", "widget": "select"},
            "position_tolerance": {"description": "Allowed position error in meters.", "step": 0.001},
            "position": {"description": "Gripper command position. Smaller values close more tightly.", "step": 0.01},
            "relation": {"description": "Spatial relation to verify.", "widget": "select"},
            "object_a": {"description": "First object in the relation.", "source": "world_state.objects"},
            "object_b": {"description": "Second object in the relation.", "source": "world_state.objects"},
        }
        examples = {
            "move.z_offset": [0.04, 0.105, 0.16, 0.205],
            "move.tcp_z": [0.04, 0.09, 0.12],
            "move_cartesian_path.z_offset": [0.04, 0.105],
            "move_cartesian_path.delta": [{"x": 0, "y": 0, "z": 0.12}, {"x": 0.12, "y": 0, "z": 0}],
            "close_gripper.position": [0.3],
        }
        enriched = {}
        for name, spec in parameters.items():
            item = dict(spec or {})
            hint = dict(defaults.get(name, {}))
            item.setdefault("description", hint.pop("description", ""))
            ui = dict(item.get("ui") or {})
            for key in ("widget", "source", "step", "safety_note"):
                if key in hint and key not in item and key not in ui:
                    if key in ("widget", "source", "step"):
                        ui[key] = hint[key]
                    else:
                        item[key] = hint[key]
            if "enum" in item:
                ui.setdefault("widget", "select")
            if item.get("type") == "number":
                ui.setdefault("widget", "number")
                ui.setdefault("step", 0.01)
            if item.get("type") == "object":
                ui.setdefault("widget", "object_json")
            example_key = f"{skill_id}.{name}"
            if example_key in examples:
                item.setdefault("examples", examples[example_key])
            if ui:
                item["ui"] = ui
            enriched[name] = item
        return enriched

    def handle_prompt(self):
        body = self.read_body()
        command = body.get("command", "")
        provider = self.planner_provider(body.get("provider", "openai"))
        model = body.get("model") or self.default_model(provider)
        command_args = [
            "ros2",
            "run",
            "task_executor",
            "generate_skill_plan.py",
            command,
            "--provider",
            provider,
            "--model",
            model,
            "--dry-run",
        ]
        self.add_ollama_url_arg(command_args, provider, self.request_ollama_url(body))
        result = self.run_command(command_args, timeout=20)
        if result["returncode"] != 0:
            self.send_json(result, HTTPStatus.BAD_GATEWAY)
            return
        self.send_json({"prompt": result["stdout"], "stderr": result["stderr"]})

    def handle_generate_plan(self):
        body = self.read_body()
        command = body.get("command", "")
        provider = self.planner_provider(body.get("provider", "openai"))
        model = body.get("model") or self.default_model(provider)
        model_timeout, command_timeout = self.request_generation_timeouts(body, provider, model)
        num_predict = self.request_num_predict(body)
        ollama_num_ctx = self.request_ollama_num_ctx(body)
        ollama_url = self.request_ollama_url(body)
        with tempfile.NamedTemporaryFile("w+", suffix=".json", delete=False) as stream:
            output_path = stream.name
        command_args = [
            "ros2",
            "run",
            "task_executor",
            "generate_skill_plan.py",
            command,
            "--provider",
            provider,
            "--model",
            model,
            "--timeout-sec",
            str(model_timeout),
            "--num-predict",
            str(num_predict),
            "--ollama-num-ctx",
            str(ollama_num_ctx),
            "--output",
            output_path,
        ]
        self.add_ollama_url_arg(command_args, provider, ollama_url)
        result = self.run_command(command_args, timeout=command_timeout)
        if result["returncode"] != 0:
            self.send_json(result, HTTPStatus.BAD_GATEWAY)
            return
        try:
            plan = json.loads(Path(output_path).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            self.send_json({"error": str(exc), **result}, HTTPStatus.BAD_GATEWAY)
            return
        self.send_json({
            "plan": plan,
            "step_statuses": self.make_step_statuses(plan, "pending"),
            "stdout": result["stdout"],
            "stderr": result["stderr"],
        })

    def default_model(self, provider):
        provider = self.planner_provider(provider)
        if provider == "ollama":
            return "qwen3.5:27b-q4_K_M"
        if provider == "gemini":
            return "gemini-2.5-flash"
        return "gpt-5.2"

    def planner_provider(self, provider):
        if provider == "remote_ollama":
            return "ollama"
        return provider

    def generation_timeouts(self, provider, model):
        if provider == "ollama" and "qwen" in (model or "").lower():
            return 600, 660
        if provider == "ollama":
            return 240, 300
        if provider == "gemini":
            return 180, 240
        return 180, 240

    def request_generation_timeouts(self, body, provider, model):
        timeout_sec = self.parse_timeout_sec(body.get("timeout_sec"))
        if timeout_sec is not None:
            return timeout_sec, timeout_sec + 60
        return self.generation_timeouts(provider, model)

    def parse_timeout_sec(self, value):
        if value in (None, ""):
            return None
        try:
            timeout_sec = int(value)
        except (TypeError, ValueError):
            return None
        return min(max(timeout_sec, 30), 7200)

    def request_num_predict(self, body):
        try:
            num_predict = int(body.get("num_predict", 4096))
        except (TypeError, ValueError):
            return 4096
        return min(max(num_predict, 512), 32768)

    def request_ollama_num_ctx(self, body):
        try:
            num_ctx = int(body.get("ollama_num_ctx", os.environ.get("OLLAMA_NUM_CTX", 16384)))
        except (TypeError, ValueError):
            return 16384
        return min(max(num_ctx, 4096), 65536)

    def request_ollama_url(self, body):
        value = (body.get("ollama_url") or os.environ.get("OLLAMA_URL") or "").strip()
        return value

    def add_ollama_url_arg(self, command, provider, ollama_url):
        if provider == "ollama" and ollama_url:
            command.extend(["--ollama-url", ollama_url])

    def handle_generate_plan_async(self):
        body = self.read_body()
        command = body.get("command", "")
        provider = self.planner_provider(body.get("provider", "openai"))
        model = body.get("model") or self.default_model(provider)
        model_timeout, command_timeout = self.request_generation_timeouts(body, provider, model)
        num_predict = self.request_num_predict(body)
        ollama_num_ctx = self.request_ollama_num_ctx(body)
        ollama_url = self.request_ollama_url(body)
        if not command.strip():
            self.send_json({"error": "command is required"}, HTTPStatus.BAD_REQUEST)
            return
        job = self.start_generation_job(command, provider, model, model_timeout, command_timeout, num_predict, ollama_num_ctx, ollama_url)
        self.send_json({
            "job_id": job["job_id"],
            "done": False,
            "progress": job["progress"],
            "log": job["log"],
        })

    def handle_generation_status(self):
        job_id = self.path.rsplit("/", 1)[-1]
        with GENERATION_LOCK:
            job = GENERATION_JOBS.get(job_id)
            if job is None:
                self.send_json({"error": "generation job not found"}, HTTPStatus.NOT_FOUND)
                return
            payload = {
                "job_id": job["job_id"],
                "done": job["done"],
                "returncode": job["returncode"],
                "progress": job["progress"],
                "plan": job["plan"],
                "step_statuses": job["step_statuses"],
                "stdout": job["stdout"],
                "stderr": job["stderr"],
                "log": job["log"],
                "error": job["error"],
            }
        status = HTTPStatus.OK if payload["returncode"] in (None, 0) else HTTPStatus.BAD_GATEWAY
        self.send_json(payload, status)

    def handle_validate_plan(self):
        body = self.read_body()
        plan = body.get("plan")
        result = self.run_plan_command(plan, ["--validate-only"], timeout=30)
        result["step_statuses"] = self.validation_statuses(plan, result)
        status = HTTPStatus.OK if result["returncode"] == 0 else HTTPStatus.BAD_REQUEST
        self.send_json(result, status)

    def handle_execute_plan(self):
        body = self.read_body()
        plan = body.get("plan")
        result = self.run_plan_command(plan, [], timeout=600)
        result["step_statuses"] = self.execution_statuses(plan, result)
        status = HTTPStatus.OK if result["returncode"] == 0 else HTTPStatus.BAD_GATEWAY
        self.send_json(result, status)

    def handle_execute_plan_async(self):
        body = self.read_body()
        plan = body.get("plan")
        if not self.plan_steps(plan):
            self.send_json({"error": "plan must contain steps"}, HTTPStatus.BAD_REQUEST)
            return
        job = self.start_execution_job(plan)
        self.send_json({
            "job_id": job["job_id"],
            "step_statuses": job["step_statuses"],
            "done": False,
            "log": "",
        })

    def handle_execution_status(self):
        job_id = self.path.rsplit("/", 1)[-1]
        with EXECUTION_LOCK:
            job = EXECUTION_JOBS.get(job_id)
            if job is None:
                self.send_json({"error": "execution job not found"}, HTTPStatus.NOT_FOUND)
                return
            payload = {
                "job_id": job["job_id"],
                "done": job["done"],
                "returncode": job["returncode"],
                "step_statuses": job["step_statuses"],
                "log": job["log"],
                "error": job["error"],
                "stopped": job.get("stopped", False),
            }
        status = HTTPStatus.OK if payload["returncode"] in (None, 0) else HTTPStatus.BAD_GATEWAY
        self.send_json(payload, status)

    def handle_stop_execution(self):
        job_id = self.path.strip("/").split("/")[-2]
        process = None
        with EXECUTION_LOCK:
            job = EXECUTION_JOBS.get(job_id)
            if job is None:
                self.send_json({"error": "execution job not found"}, HTTPStatus.NOT_FOUND)
                return
            if job["done"]:
                self.send_json({
                    "job_id": job_id,
                    "done": True,
                    "returncode": job["returncode"],
                    "step_statuses": job["step_statuses"],
                    "log": job["log"],
                    "error": job["error"],
                    "stopped": job.get("stopped", False),
                })
                return
            job["stop_requested"] = True
            job["stopped"] = True
            job["done"] = True
            job["returncode"] = -signal.SIGTERM
            job["error"] = "execution stopped by user"
            job["log"] += "execution stop requested by user\n"
            self.mark_running_failed(job, "execution stopped by user")
            process = job.get("process")

        if process is not None and process.poll() is None:
            threading.Thread(
                target=self.stop_process_tree,
                args=(process,),
                daemon=True,
            ).start()

        with EXECUTION_LOCK:
            job = EXECUTION_JOBS[job_id]
            payload = {
                "job_id": job_id,
                "done": job["done"],
                "returncode": job["returncode"],
                "step_statuses": job["step_statuses"],
                "log": job["log"],
                "error": job["error"],
                "stopped": job.get("stopped", False),
            }
        self.send_json(payload)

    def stop_process_tree(self, process):
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            return
        except OSError:
            try:
                process.terminate()
            except OSError:
                return
        try:
            process.wait(timeout=3)
            return
        except subprocess.TimeoutExpired:
            pass

        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            return
        except OSError:
            try:
                process.kill()
            except OSError:
                return

    def handle_stt(self):
        content_type = self.headers.get("Content-Type", "")
        if not content_type.startswith("multipart/form-data"):
            self.send_json({"error": "POST /api/stt expects multipart/form-data"}, HTTPStatus.BAD_REQUEST)
            return

        form = cgi.FieldStorage(
            fp=self.rfile,
            headers=self.headers,
            environ={
                "REQUEST_METHOD": "POST",
                "CONTENT_TYPE": content_type,
                "CONTENT_LENGTH": self.headers.get("Content-Length", "0"),
            },
        )
        audio = form["audio"] if "audio" in form else None
        if audio is None or not getattr(audio, "file", None):
            self.send_json({"error": "missing audio file field"}, HTTPStatus.BAD_REQUEST)
            return

        model_name = self.form_value(form, "model", "tiny")
        language = self.form_value(form, "language", "zh")
        suffix = Path(getattr(audio, "filename", "") or "audio.webm").suffix or ".webm"
        with tempfile.NamedTemporaryFile("wb", suffix=suffix, delete=False) as stream:
            stream.write(audio.file.read())
            audio_path = stream.name

        try:
            text, segments = self.transcribe_audio(audio_path, model_name, language)
        except ImportError as exc:
            self.send_json({
                "error": str(exc),
                "hint": "Install M8 dependencies with scripts/setup_m8_stt.sh, then restart the Web UI.",
            }, HTTPStatus.SERVICE_UNAVAILABLE)
            return
        except Exception as exc:
            self.send_json({"error": f"STT failed: {exc}"}, HTTPStatus.BAD_GATEWAY)
            return

        self.send_json({
            "text": text,
            "model": model_name,
            "language": language,
            "segments": segments,
        })

    def form_value(self, form, name, default):
        if name not in form:
            return default
        value = form[name].value
        return value if value else default

    def transcribe_audio(self, audio_path, model_name, language):
        try:
            from faster_whisper import WhisperModel
        except ImportError as exc:
            raise ImportError("faster-whisper is not installed") from exc

        with STT_LOCK:
            model = STT_MODELS.get(model_name)
            if model is None:
                model = WhisperModel(model_name, device="cpu", compute_type="int8")
                STT_MODELS[model_name] = model

        segments_iter, info = model.transcribe(
            audio_path,
            language=language or None,
            vad_filter=True,
            beam_size=5,
        )
        segments = []
        texts = []
        for segment in segments_iter:
            text = segment.text.strip()
            if text:
                texts.append(text)
            segments.append({
                "start": round(segment.start, 2),
                "end": round(segment.end, 2),
                "text": text,
            })
        return "".join(texts).strip(), segments

    def run_plan_command(self, plan, extra_args, timeout):
        with tempfile.NamedTemporaryFile("w+", suffix=".json", delete=False) as stream:
            json.dump(plan, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
            path = stream.name
        return self.run_command(
            ["ros2", "run", "task_executor", "execute_skill_plan.py", path, *extra_args],
            timeout=timeout,
        )

    def start_generation_job(
        self,
        command_text,
        provider,
        model,
        model_timeout=None,
        command_timeout=None,
        num_predict=4096,
        ollama_num_ctx=16384,
        ollama_url="",
    ):
        job_id = uuid.uuid4().hex
        if model_timeout is None or command_timeout is None:
            model_timeout, command_timeout = self.generation_timeouts(provider, model)
        with tempfile.NamedTemporaryFile("w+", suffix=".json", delete=False) as stream:
            output_path = stream.name

        command = [
            "ros2",
            "run",
            "task_executor",
            "generate_skill_plan.py",
            command_text,
            "--provider",
            provider,
            "--model",
            model,
            "--timeout-sec",
            str(model_timeout),
            "--num-predict",
            str(num_predict),
            "--ollama-num-ctx",
            str(ollama_num_ctx),
            "--output",
            output_path,
        ]
        self.add_ollama_url_arg(command, provider, ollama_url)
        endpoint_text = f", url {ollama_url}" if provider == "ollama" and ollama_url else ""
        job = {
            "job_id": job_id,
            "command_text": command_text,
            "provider": provider,
            "model": model,
            "ollama_url": ollama_url,
            "output_path": output_path,
            "model_timeout": model_timeout,
            "num_predict": num_predict,
            "ollama_num_ctx": ollama_num_ctx,
            "timeout": command_timeout,
            "done": False,
            "returncode": None,
            "progress": f"starting {provider}:{model} (timeout {model_timeout}s, max tokens {num_predict}, context {ollama_num_ctx}{endpoint_text})",
            "plan": None,
            "step_statuses": [],
            "stdout": "",
            "stderr": "",
            "log": f"starting {provider}:{model} with timeout {model_timeout}s, max tokens {num_predict}, context {ollama_num_ctx}{endpoint_text}\n",
            "error": "",
        }
        with GENERATION_LOCK:
            GENERATION_JOBS[job_id] = job

        env = os.environ.copy()
        env.setdefault("ROS_LOG_DIR", "/tmp/ros_logs")
        thread = threading.Thread(
            target=self.run_generation_job,
            args=(job_id, command, env),
            daemon=True,
        )
        thread.start()
        return job

    def run_generation_job(self, job_id, command, env):
        with GENERATION_LOCK:
            job = GENERATION_JOBS[job_id]
            output_path = job["output_path"]
            model = job["model"]
            timeout = job["timeout"]
        started_at = time.monotonic()

        try:
            process = subprocess.Popen(
                command,
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                env=env,
                start_new_session=True,
            )
        except OSError as exc:
            with GENERATION_LOCK:
                job = GENERATION_JOBS[job_id]
                job["done"] = True
                job["returncode"] = 127
                job["error"] = str(exc)
                job["stderr"] = str(exc)
                job["progress"] = "generation failed"
                job["log"] += f"{exc}\n"
            return

        output = ""
        last_tick = -1
        while True:
            try:
                chunk, _ = process.communicate(timeout=1)
                output += chunk or ""
                break
            except subprocess.TimeoutExpired:
                elapsed = int(time.monotonic() - started_at)
                if elapsed > timeout:
                    process.kill()
                    chunk, _ = process.communicate()
                    output += chunk or ""
                    with GENERATION_LOCK:
                        job = GENERATION_JOBS[job_id]
                        job["done"] = True
                        job["returncode"] = 124
                        job["stdout"] = output
                        job["stderr"] = f"generation timed out after {timeout} seconds"
                        job["error"] = job["stderr"]
                        job["progress"] = "generation timed out"
                        job["log"] += f"generation timed out after {timeout} seconds\n"
                    return
                tick = elapsed // 10
                if tick != last_tick:
                    last_tick = tick
                    progress = f"generating with {model} ({elapsed}s elapsed)"
                    with GENERATION_LOCK:
                        job = GENERATION_JOBS[job_id]
                        job["progress"] = progress
                        job["log"] += f"{progress}\n"

        returncode = process.returncode
        plan = None
        error = ""
        if returncode == 0:
            try:
                plan = json.loads(Path(output_path).read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                returncode = 1
                error = str(exc)
        else:
            error = self.last_log_line(output) or f"command failed with return code {returncode}"

        with GENERATION_LOCK:
            job = GENERATION_JOBS[job_id]
            job["done"] = True
            job["returncode"] = returncode
            job["plan"] = plan
            job["step_statuses"] = self.make_step_statuses(plan, "pending") if plan else []
            job["stdout"] = output
            job["stderr"] = "" if returncode == 0 else output
            job["error"] = error
            job["progress"] = "plan generated" if returncode == 0 else "generation failed"
            job["log"] += output
            if error:
                job["log"] += f"{error}\n"

    def start_execution_job(self, plan):
        job_id = uuid.uuid4().hex
        with tempfile.NamedTemporaryFile("w+", suffix=".json", delete=False) as stream:
            json.dump(plan, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
            path = stream.name

        job = {
            "job_id": job_id,
            "plan": plan,
            "path": path,
            "done": False,
            "returncode": None,
            "log": "",
            "error": "",
            "current_step": None,
            "process": None,
            "stop_requested": False,
            "stopped": False,
            "step_statuses": self.make_step_statuses(plan, "pending"),
        }
        with EXECUTION_LOCK:
            EXECUTION_JOBS[job_id] = job

        command = ["ros2", "run", "task_executor", "execute_skill_plan.py", path]
        env = os.environ.copy()
        env.setdefault("ROS_LOG_DIR", "/tmp/ros_logs")
        thread = threading.Thread(
            target=self.run_execution_job,
            args=(job_id, command, env),
            daemon=True,
        )
        thread.start()
        return job

    def run_execution_job(self, job_id, command, env):
        with EXECUTION_LOCK:
            job = EXECUTION_JOBS[job_id]
            if job.get("stop_requested"):
                job["done"] = True
                job["returncode"] = -15
                job["stopped"] = True
                job["error"] = "execution stopped by user"
                self.mark_running_failed(job, job["error"])
                return
        try:
            process = subprocess.Popen(
                command,
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                env=env,
                start_new_session=True,
            )
            with EXECUTION_LOCK:
                job = EXECUTION_JOBS[job_id]
                job["process"] = process
                if job.get("stop_requested") and process.poll() is None:
                    threading.Thread(
                        target=self.stop_process_tree,
                        args=(process,),
                        daemon=True,
                    ).start()
        except OSError as exc:
            with EXECUTION_LOCK:
                job = EXECUTION_JOBS[job_id]
                job["done"] = True
                job["returncode"] = 127
                job["error"] = str(exc)
                job["log"] += f"{exc}\n"
                self.mark_running_failed(job, str(exc))
            return

        try:
            with process.stdout:
                for line in process.stdout:
                    with EXECUTION_LOCK:
                        job = EXECUTION_JOBS[job_id]
                        job["log"] += line
                        self.update_execution_progress_from_line(job, line)

            returncode = process.wait()
        except Exception as exc:
            returncode = 1
            with EXECUTION_LOCK:
                job = EXECUTION_JOBS[job_id]
                message = f"execution monitor failed: {exc}"
                job["returncode"] = returncode
                job["done"] = True
                job["error"] = message
                job["log"] += f"{message}\n"
                self.mark_running_failed(job, message)
            return

        with EXECUTION_LOCK:
            job = EXECUTION_JOBS[job_id]
            job["process"] = None
            if job.get("stop_requested"):
                job["returncode"] = returncode
                job["done"] = True
                job["stopped"] = True
                job["error"] = "execution stopped by user"
                job["log"] += "execution stopped by user\n"
                self.mark_running_failed(job, job["error"])
                return
            job["returncode"] = returncode
            job["done"] = True
            if returncode == 0:
                for status in job["step_statuses"]:
                    status["state"] = "ok"
                    status["message"] = ""
            else:
                message = self.last_log_line(job["log"]) or f"command failed with return code {returncode}"
                job["error"] = message
                self.mark_running_failed(job, message)

    def update_execution_progress_from_line(self, job, line):
        steps = self.plan_steps(job["plan"])
        for step in steps:
            marker = f"step {step.get('step')}: {step.get('skill')}"
            if marker in line:
                step_number = step.get("step")
                previous = job.get("current_step")
                if previous is not None and previous != step_number:
                    self.set_step_state(job, previous, "ok")
                job["current_step"] = step_number
                self.set_step_state(job, step_number, "running")
                return

    def set_step_state(self, job, step_number, state, message=""):
        for status in job["step_statuses"]:
            if status.get("step") == step_number:
                status["state"] = state
                status["message"] = message
                return

    def mark_running_failed(self, job, message):
        failed_step = job.get("current_step")
        if failed_step is None and job["step_statuses"]:
            failed_step = job["step_statuses"][0].get("step")
        for status in job["step_statuses"]:
            step_number = status.get("step")
            if failed_step is not None and step_number < failed_step and status["state"] == "running":
                status["state"] = "ok"
            elif step_number == failed_step:
                status["state"] = "failed"
                status["message"] = message
            elif failed_step is not None and step_number > failed_step and status["state"] == "running":
                status["state"] = "pending"

    def last_log_line(self, log):
        lines = [line.strip() for line in log.splitlines() if line.strip()]
        for line in reversed(lines):
            if "[ERROR]" in line or "RuntimeError:" in line or "Traceback" in line:
                return line
        return lines[-1] if lines else ""

    def plan_steps(self, plan):
        if isinstance(plan, dict) and isinstance(plan.get("plan"), list):
            return plan["plan"]
        return []

    def make_step_statuses(self, plan, state, message=""):
        return [
            {
                "step": step.get("step"),
                "skill": step.get("skill"),
                "state": state,
                "message": message,
            }
            for step in self.plan_steps(plan)
        ]

    def validation_statuses(self, plan, result):
        if result["returncode"] == 0:
            return self.make_step_statuses(plan, "ok")
        failed_step = self.infer_failed_step(plan, result)
        message = self.result_message(result)
        statuses = []
        for step in self.plan_steps(plan):
            state = "failed" if step.get("step") == failed_step else "pending"
            statuses.append({
                "step": step.get("step"),
                "skill": step.get("skill"),
                "state": state,
                "message": message if state == "failed" else "",
            })
        return statuses

    def execution_statuses(self, plan, result):
        if result["returncode"] == 0:
            return self.make_step_statuses(plan, "ok")

        failed_step = self.infer_failed_step(plan, result)
        message = self.result_message(result)
        statuses = []
        for step in self.plan_steps(plan):
            step_number = step.get("step")
            if failed_step is None:
                state = "failed" if step_number == 1 else "pending"
            elif step_number < failed_step:
                state = "ok"
            elif step_number == failed_step:
                state = "failed"
            else:
                state = "pending"
            statuses.append({
                "step": step_number,
                "skill": step.get("skill"),
                "state": state,
                "message": message if state == "failed" else "",
            })
        return statuses

    def infer_failed_step(self, plan, result):
        text = f"{result.get('stdout', '')}\n{result.get('stderr', '')}"
        steps = self.plan_steps(plan)

        current_step = None
        for step in steps:
            marker = f"step {step.get('step')}: {step.get('skill')}"
            if marker in text:
                current_step = step.get("step")
        if current_step is not None and result.get("returncode") != 0:
            return current_step

        for step in steps:
            skill = str(step.get("skill"))
            if skill and skill in text:
                return step.get("step")
        return steps[0].get("step") if steps else None

    def result_message(self, result):
        for source in (result.get("stderr", ""), result.get("stdout", "")):
            lines = [line.strip() for line in source.splitlines() if line.strip()]
            if lines:
                return lines[-1]
        return f"command failed with return code {result.get('returncode')}"


def parse_args():
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080)
    return parser.parse_args()


def main():
    args = parse_args()
    server = ThreadingHTTPServer((args.host, args.port), TaskUIHandler)
    print(f"Robot Task Planner: http://{args.host}:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
