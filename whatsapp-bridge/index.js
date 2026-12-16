/**
 * Puente Baileys (WhatsApp Web) para el CRM inteligente.
 *
 * - Vincula un número escaneando un QR (no requiere app de Meta ni SMS).
 * - Reenvía los mensajes entrantes al webhook del CRM:
 *     POST ${CRM_URL}/api/channels/whatsapp/webhook
 *   con el payload normalizado {external_id, text, contact}.
 * - Expone un HTTP local para que el CRM envíe respuestas:
 *     POST /send   {to, text}   (to = número o JID)
 *     GET  /health              estado de la conexión
 *     GET  /qr                  último QR como texto (si hace falta vincular)
 *     GET  /qr.png              último QR como imagen
 *     GET  /                    página mínima para escanear el QR desde el navegador
 *
 * Variables de entorno:
 *   BRIDGE_PORT             puerto HTTP (8091)
 *   BRIDGE_HOST             interfaz de escucha (127.0.0.1)
 *   BRIDGE_AUTH_DIR         directorio de credenciales (../data/whatsapp_auth)
 *   BRIDGE_TOKEN            si se define, /send exige Authorization: Bearer <token>
 *   CRM_URL                 URL base del CRM (http://127.0.0.1:8000)
 *   CHANNEL_WEBHOOK_TOKEN   si se define, se envía como X-Webhook-Token al CRM
 *   BRIDGE_FORWARD          "1" (por defecto) reenvía los entrantes al CRM; "0" deja la
 *                           sesión solo como emisor (sesión del usuario simulada: sus
 *                           mensajes van al CRM por /send, pero las respuestas del CRM
 *                           no se reenvían, evitando realimentación)
 *   BRIDGE_IGNORE_FROM      números separados por coma cuyos mensajes se descartan
 */
import http from "node:http";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { existsSync, mkdirSync, readFileSync } from "node:fs";
import makeWASocket, {
  DisconnectReason,
  fetchLatestBaileysVersion,
  useMultiFileAuthState,
} from "@whiskeysockets/baileys";
import pino from "pino";
import QRCode from "qrcode";
import qrcodeTerminal from "qrcode-terminal";

const __dirname = path.dirname(fileURLToPath(import.meta.url));

const PORT = Number(process.env.BRIDGE_PORT || 8091);
const HOST = process.env.BRIDGE_HOST || "127.0.0.1";
const AUTH_DIR = path.resolve(
  process.env.BRIDGE_AUTH_DIR || path.join(__dirname, "..", "data", "whatsapp_auth"),
);
const TOKEN = process.env.BRIDGE_TOKEN || "";
const CRM_URL = (process.env.CRM_URL || "http://127.0.0.1:8000").replace(/\/+$/, "");
const WEBHOOK_TOKEN = process.env.CHANNEL_WEBHOOK_TOKEN || "";
const FORWARD = (process.env.BRIDGE_FORWARD || "1") !== "0";
const IGNORE_FROM = new Set(
  (process.env.BRIDGE_IGNORE_FROM || "")
    .split(",")
    .map((value) => value.replace(/\D/g, ""))
    .filter(Boolean),
);

mkdirSync(AUTH_DIR, { recursive: true });

const logger = pino({ level: process.env.BRIDGE_LOG_LEVEL || "warn" });

let sock = null;
let connected = false;
let latestQr = null;
let me = null;
let reconnectTimer = null;

function digits(value) {
  return String(value || "").replace(/\D/g, "");
}

function toJid(value) {
  const raw = String(value || "").trim();
  if (raw.includes("@")) return raw;
  const number = digits(raw);
  return number ? `${number}@s.whatsapp.net` : "";
}

function extractText(message) {
  if (!message) return "";
  return (
    message.conversation ||
    message.extendedTextMessage?.text ||
    message.imageMessage?.caption ||
    message.videoMessage?.caption ||
    ""
  ).trim();
}

function isDirectChat(jid) {
  // WhatsApp puede entregar el chat como JID normal (@s.whatsapp.net) o como identidad
  // ligada (@lid); ambos son chats directos.
  return typeof jid === "string"
    && (jid.endsWith("@s.whatsapp.net") || jid.endsWith("@lid"));
}

function lidToPhoneFromDisk(lid) {
  // Baileys persiste el mapeo identidad ligada <-> teléfono en el directorio de
  // credenciales: `lid-mapping-<lid>_reverse.json` contiene el teléfono del contacto.
  const file = path.join(AUTH_DIR, `lid-mapping-${lid}_reverse.json`);
  if (!existsSync(file)) return "";
  try {
    return digits(readFileSync(file, "utf8"));
  } catch {
    return "";
  }
}

async function resolveSenderPhone(message) {
  // Devuelve el teléfono del remitente resolviendo el JID LID si hace falta.
  const key = message?.key || {};
  const direct = [key.participant, key.remoteJid, message?.message?.sender]
    .filter((jid) => typeof jid === "string" && jid.endsWith("@s.whatsapp.net"))
    .map((jid) => digits(jid.split("@")[0]))
    .find(Boolean);
  if (direct) return direct;

  const lid = [key.remoteJid, key.participant, message?.message?.senderLid]
    .filter((jid) => typeof jid === "string" && jid.endsWith("@lid"))
    .map((jid) => jid.split("@")[0])
    .find(Boolean);
  if (!lid) return "";

  const fromDisk = lidToPhoneFromDisk(lid);
  if (fromDisk) return fromDisk;

  try {
    const pnJid = await sock?.signalRepository?.lidMapping?.getPNForLID(lid);
    return pnJid ? digits(String(pnJid).split("@")[0]) : "";
  } catch (error) {
    console.error(`[entrante] no se pudo resolver el LID ${lid}: ${error.message}`);
    return "";
  }
}

async function forwardToCrm(message) {
  const text = extractText(message.message);
  const jid = message.key?.remoteJid || "";
  if (!text || message.key?.fromMe || !isDirectChat(jid)) return;

  const phone = await resolveSenderPhone(message);
  if (!phone) {
    console.error("[entrante] no se pudo determinar el teléfono del remitente");
    return;
  }
  if (IGNORE_FROM.has(phone)) return;
  if (!FORWARD) return;
  const pushName = message.pushName || "";
  const externalId = String(message.key?.id || `${Date.now()}`);
  const payload = {
    external_id: externalId,
    text,
    contact: { name: pushName, whatsapp: phone, channel: "whatsapp" },
  };
  const headers = { "Content-Type": "application/json" };
  if (WEBHOOK_TOKEN) headers["X-Webhook-Token"] = WEBHOOK_TOKEN;

  for (let attempt = 1; attempt <= 3; attempt += 1) {
    try {
      const response = await fetch(`${CRM_URL}/api/channels/whatsapp/webhook`, {
        method: "POST",
        headers,
        body: JSON.stringify(payload),
      });
      if (!response.ok) {
        const body = await response.text().catch(() => "");
        throw new Error(`CRM respondió HTTP ${response.status}: ${body.slice(0, 200)}`);
      }
      console.log(`[entrante] ${phone}: ${text.slice(0, 80)}`);
      return;
    } catch (error) {
      console.error(`[entrante] fallo al reenviar al CRM (intento ${attempt}/3): ${error.message}`);
      if (attempt < 3) await new Promise((r) => setTimeout(r, 1000 * attempt));
    }
  }
}

async function start() {
  const { state, saveCreds } = await useMultiFileAuthState(AUTH_DIR);
  let version;
  try {
    ({ version } = await fetchLatestBaileysVersion());
  } catch {
    version = undefined;
  }

  sock = makeWASocket({
    auth: state,
    version,
    logger,
    printQRInTerminal: false,
    // WhatsApp entrega las notificaciones de mensajes a los dispositivos vinculados solo
    // cuando estos están "disponibles": sin presencia ni sincronización completa, el puente
    // se conecta pero nunca recibe los eventos `messages.upsert` de los clientes.
    syncFullHistory: true,
    markOnlineOnConnect: true,
  });

  sock.ev.on("creds.update", saveCreds);

  sock.ev.on("connection.update", (update) => {
    const { connection, lastDisconnect, qr } = update;
    if (qr) {
      latestQr = qr;
      console.log("\n===== Vincula WhatsApp =====\n");
      qrcodeTerminal.generate(qr, { small: true });
      console.log(`O abre http://${HOST}:${PORT}/ para escanear el QR desde el navegador\n`);
    }
    if (connection === "open") {
      connected = true;
      latestQr = null;
      me = sock.user?.id || null;
      console.log(`[baileys] conectado como ${me}`);
      // Presencia "disponible": sin ella WhatsApp no empuja las notificaciones de mensajes
      // a este dispositivo vinculado.
      sock.sendPresenceUpdate("available").catch(() => {});
    }
    if (connection === "close") {
      connected = false;
      me = null;
      const code = lastDisconnect?.error?.output?.statusCode;
      const loggedOut = code === DisconnectReason.loggedOut;
      console.error(`[baileys] conexión cerrada (código ${code ?? "?"})${loggedOut ? " — sesión cerrada, hay que volver a vincular" : ""}`);
      if (loggedOut) {
        latestQr = null;
        return;
      }
      clearTimeout(reconnectTimer);
      reconnectTimer = setTimeout(() => {
        start().catch((error) => console.error(`[baileys] error al reconectar: ${error.message}`));
      }, 3000);
    }
  });

  sock.ev.on("messages.upsert", ({ messages, type }) => {
    for (const message of messages || []) {
      console.log(
        `[evento] tipo=${type} jid=${message.key?.remoteJid || "-"} ` +
        `deYo=${Boolean(message.key?.fromMe)} texto=${String(extractText(message.message) || "").slice(0, 60)}`,
      );
      if (type !== "notify") continue;
      forwardToCrm(message).catch((error) =>
        console.error(`[entrante] error inesperado: ${error.message}`),
      );
    }
  });
}

function unauthorized(req, res) {
  if (!TOKEN) return false;
  const header = req.headers.authorization || "";
  if (header === `Bearer ${TOKEN}`) return false;
  res.writeHead(401, { "Content-Type": "application/json" });
  res.end(JSON.stringify({ ok: false, error: "token inválido" }));
  return true;
}

function readJson(req) {
  return new Promise((resolve, reject) => {
    const chunks = [];
    let size = 0;
    req.on("data", (chunk) => {
      size += chunk.length;
      if (size > 1_000_000) {
        reject(new Error("cuerpo demasiado grande"));
        req.destroy();
        return;
      }
      chunks.push(chunk);
    });
    req.on("end", () => {
      try {
        resolve(chunks.length ? JSON.parse(Buffer.concat(chunks).toString("utf8")) : {});
      } catch {
        reject(new Error("JSON inválido"));
      }
    });
    req.on("error", reject);
  });
}

function json(res, status, payload) {
  res.writeHead(status, { "Content-Type": "application/json; charset=utf-8" });
  res.end(JSON.stringify(payload));
}

const server = http.createServer(async (req, res) => {
  const url = new URL(req.url, `http://${req.headers.host || `${HOST}:${PORT}`}`);

  if (req.method === "GET" && url.pathname === "/health") {
    return json(res, 200, { ok: true, connected, user: me, qr_available: Boolean(latestQr) });
  }

  if (req.method === "GET" && url.pathname === "/qr") {
    return json(res, 200, { connected, qr: connected ? null : latestQr });
  }

  if (req.method === "GET" && url.pathname === "/qr.png") {
    if (connected || !latestQr) {
      return json(res, 404, { ok: false, error: connected ? "ya está conectado" : "QR no disponible todavía" });
    }
    try {
      const png = await QRCode.toBuffer(latestQr, { width: 320, margin: 1 });
      res.writeHead(200, { "Content-Type": "image/png", "Cache-Control": "no-store" });
      return res.end(png);
    } catch (error) {
      return json(res, 500, { ok: false, error: error.message });
    }
  }

  if (req.method === "GET" && url.pathname === "/") {
    const body = `<!doctype html><html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>WhatsApp · CRM</title>
<style>body{background:#0d1117;color:#e6edf3;font-family:system-ui,sans-serif;display:flex;flex-direction:column;align-items:center;padding:40px}
img{width:320px;height:320px;background:#fff;border-radius:12px;padding:10px}code{color:#9dc1ff}</style></head>
<body><h1>Vincular WhatsApp</h1>
<p>${connected ? "Conectado como <code>" + (me || "") + "</code>" : "Escanea este código desde WhatsApp → Dispositivos vinculados → Vincular dispositivo."}</p>
${connected ? "" : '<img src="/qr.png" alt="QR de WhatsApp" onerror="setTimeout(()=>this.src=\'/qr.png?\'+Date.now(),3000)">'}
<script>setTimeout(() => location.reload(), 20000);</script>
</body></html>`;
    res.writeHead(200, { "Content-Type": "text/html; charset=utf-8" });
    return res.end(body);
  }

  if (req.method === "POST" && url.pathname === "/send") {
    if (unauthorized(req, res)) return;
    if (!connected || !sock) {
      return json(res, 503, { ok: false, error: "WhatsApp no está conectado (escanea el QR primero)" });
    }
    let body;
    try {
      body = await readJson(req);
    } catch (error) {
      return json(res, 400, { ok: false, error: error.message });
    }
    const jid = toJid(body.to);
    const text = String(body.text || "").trim();
    if (!jid) return json(res, 400, { ok: false, error: "falta 'to'" });
    if (!text) return json(res, 400, { ok: false, error: "falta 'text'" });
    try {
      const sent = await sock.sendMessage(jid, { text });
      return json(res, 200, { ok: true, id: sent?.key?.id || null, to: jid });
    } catch (error) {
      return json(res, 502, { ok: false, error: error.message });
    }
  }

  return json(res, 404, { ok: false, error: "ruta no encontrada" });
});

server.listen(PORT, HOST, () => {
  console.log(`[baileys] HTTP en http://${HOST}:${PORT} · CRM ${CRM_URL} · auth ${AUTH_DIR}`);
  start().catch((error) => {
    console.error(`[baileys] no se pudo iniciar: ${error.message}`);
    process.exitCode = 1;
  });
});
