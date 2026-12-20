import http from "node:http";
import fs from "node:fs";
import path from "node:path";
import { exec } from "node:child_process";
import { fileURLToPath } from "node:url";
import makeWASocket, {
  DisconnectReason,
  fetchLatestBaileysVersion,
  useMultiFileAuthState,
} from "@whiskeysockets/baileys";
import pino from "pino";
import QRCode from "qrcode";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT_DIR = path.resolve(__dirname, "..");
const AUTH_DIR = path.join(ROOT_DIR, "whatsapp_auth");
const GROUPS_FILE = path.join(ROOT_DIR, "whatsapp_groups.json");
const PORT = 8090;
const TIMEOUT_MS = 10 * 60 * 1000; // 10 minutes

let currentQrDataUrl = "";
let connectionStatus = "waiting_qr"; // waiting_qr | connected | failed
let statusMessage = "Starting WhatsApp session...";
let browserOpened = false;

function openBrowser(url) {
  if (browserOpened) return;
  browserOpened = true;
  const cmd =
    process.platform === "win32"
      ? `start "" "${url}"`
      : process.platform === "darwin"
        ? `open "${url}"`
        : `xdg-open "${url}"`;
  exec(cmd);
}

const server = http.createServer((req, res) => {
  if (req.url === "/status") {
    res.writeHead(200, { "Content-Type": "application/json" });
    res.end(
      JSON.stringify({
        status: connectionStatus,
        message: statusMessage,
        qr: currentQrDataUrl,
      })
    );
    return;
  }

  res.writeHead(200, { "Content-Type": "text/html; charset=utf-8" });
  res.end(`<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>WhatsApp Bot QR Link</title>
  <style>
    body { font-family: system-ui, -apple-system, sans-serif; background: #0f172a; color: #f8fafc; display: flex; align-items: center; justify-content: center; min-height: 100vh; margin: 0; }
    .card { background: #1e293b; border-radius: 16px; padding: 32px; max-width: 440px; width: 90%; text-align: center; box-shadow: 0 20px 50px rgba(0,0,0,0.4); }
    h1 { font-size: 1.35rem; margin: 0 0 8px; color: #38bdf8; }
    p { color: #cbd5e1; font-size: 0.95rem; line-height: 1.5; }
    .qr-box { background: #ffffff; padding: 16px; border-radius: 12px; display: inline-block; margin: 16px 0; min-width: 260px; min-height: 260px; }
    .qr-box img { width: 260px; height: 260px; display: block; }
    .ok { color: #4ade80; font-size: 1.2rem; font-weight: 700; margin-top: 16px; }
    .err { color: #f87171; font-weight: 600; }
  </style>
</head>
<body>
  <div class="card">
    <h1>WhatsApp Bot Session Setup</h1>
    <p>Open WhatsApp on your phone (your bot/second number) &rarr; <strong>Linked Devices</strong> &rarr; <strong>Link a Device</strong> &rarr; scan this QR code.</p>
    <div id="qr-container" class="qr-box"><p style="color:#334155;padding-top:110px;">Generating QR...</p></div>
    <p id="msg">Waiting for QR code...</p>
  </div>
  <script>
    async function poll() {
      try {
        const r = await fetch('/status');
        const data = await r.json();
        document.getElementById('msg').textContent = data.message;
        const box = document.getElementById('qr-container');
        if (data.status === 'connected') {
          box.innerHTML = '<div class="ok" style="color:#16a34a;padding-top:105px;">Connected! You can close this tab.</div>';
          return;
        }
        if (data.status === 'failed') {
          document.getElementById('msg').className = 'err';
          return;
        }
        if (data.qr) {
          box.innerHTML = '<img src="' + data.qr + '" alt="WhatsApp QR Code" />';
        }
      } catch (e) {}
      setTimeout(poll, 1500);
    }
    poll();
  </script>
</body>
</html>`);
});

server.listen(PORT, "127.0.0.1", () => {
  console.log(`QR_PAGE_URL: http://localhost:${PORT}`);
  openBrowser(`http://localhost:${PORT}`);
});

const timeoutTimer = setTimeout(() => {
  connectionStatus = "failed";
  statusMessage = "Timed out waiting for QR scan.";
  console.error("WA_LOGIN_TIMEOUT");
  server.close();
  process.exit(1);
}, TIMEOUT_MS);

async function startSocket() {
  fs.mkdirSync(AUTH_DIR, { recursive: true });
  const { state, saveCreds } = await useMultiFileAuthState(AUTH_DIR);
  const { version } = await fetchLatestBaileysVersion();

  const sock = makeWASocket({
    version,
    auth: state,
    logger: pino({ level: "silent" }),
    browser: ["LinkedInDailyBot", "Chrome", "124.0.0"],
    printQRInTerminal: false,
    syncFullHistory: false,
  });

  sock.ev.on("creds.update", saveCreds);

  sock.ev.on("connection.update", async (update) => {
    const { connection, lastDisconnect, qr } = update;

    if (qr) {
      currentQrDataUrl = await QRCode.toDataURL(qr, { width: 320, margin: 2 });
      connectionStatus = "waiting_qr";
      statusMessage = "QR ready. Please scan from Linked Devices on your phone.";
      console.log("QR_UPDATED");
    }

    if (connection === "open") {
      clearTimeout(timeoutTimer);
      connectionStatus = "connected";
      statusMessage = "WhatsApp session connected and saved!";
      console.log("WA_CONNECTED:", sock.user?.id || "unknown");

      try {
        // Wait briefly for group metadata sync
        await new Promise((r) => setTimeout(r, 2500));
        const groupsMap = await sock.groupFetchAllParticipating();
        const groups = Object.values(groupsMap).map((g) => ({
          id: g.id,
          subject: g.subject || "",
          size: g.size || (g.participants ? g.participants.length : 0),
          announce: Boolean(g.announce),
          isCommunity: Boolean(g.isCommunity),
          isCommunityAnnounce: Boolean(g.isCommunityAnnounce),
          linkedParent: g.linkedParent || null,
        }));
        groups.sort((a, b) => a.subject.localeCompare(b.subject));
        fs.writeFileSync(GROUPS_FILE, JSON.stringify(groups, null, 2), "utf-8");
        console.log(`GROUPS_SAVED: ${groups.length}`);
        for (const g of groups) {
          const tags = [
            g.isCommunity ? "COMMUNITY" : "",
            g.isCommunityAnnounce ? "ANNOUNCEMENTS" : "",
            g.announce ? "ADMIN_ONLY" : "OPEN",
          ]
            .filter(Boolean)
            .join(",");
          console.log(`GROUP | ${g.id} | ${g.subject} | members=${g.size} | ${tags}`);
        }
      } catch (err) {
        console.error("GROUP_FETCH_WARN:", err.message);
      }

      setTimeout(() => {
        try {
          sock.end(undefined);
        } catch {}
        server.close();
        process.exit(0);
      }, 1500);
    }

    if (connection === "close") {
      const code = lastDisconnect?.error?.output?.statusCode;
      if (code === DisconnectReason.loggedOut) {
        clearTimeout(timeoutTimer);
        connectionStatus = "failed";
        statusMessage = "Logged out. Please delete whatsapp_auth and retry.";
        console.error("WA_LOGGED_OUT");
        server.close();
        process.exit(1);
      } else if (connectionStatus !== "connected") {
        // Reconnect automatically (e.g. 515 restartRequired right after QR scan)
        console.log(`Reconnecting WhatsApp socket (code=${code})...`);
        setTimeout(startSocket, 1000);
      }
    }
  });
}

startSocket().catch((err) => {
  console.error("WA_LOGIN_FATAL:", err);
  process.exit(1);
});
