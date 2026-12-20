import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import makeWASocket, {
  DisconnectReason,
  fetchLatestBaileysVersion,
  useMultiFileAuthState,
} from "@whiskeysockets/baileys";
import pino from "pino";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT_DIR = path.resolve(__dirname, "..");
const AUTH_DIR = path.join(ROOT_DIR, "whatsapp_auth");
const GROUPS_FILE = path.join(ROOT_DIR, "whatsapp_groups.json");

function parseArgs(argv) {
  const args = {};
  for (let i = 2; i < argv.length; i++) {
    const key = argv[i];
    if (key.startsWith("--") && i + 1 < argv.length) {
      args[key.slice(2)] = argv[++i];
    }
  }
  return args;
}

const args = parseArgs(process.argv);
const targetGroup = (args.group || process.env.WHATSAPP_GROUP || "").trim();
const imagePath = (args.image || process.env.WHATSAPP_IMAGE || "").trim();
const captionFile = (args["caption-file"] || process.env.WHATSAPP_CAPTION_FILE || "").trim();
const captionText = captionFile && fs.existsSync(captionFile)
  ? fs.readFileSync(captionFile, "utf-8").trim()
  : (args.caption || process.env.WHATSAPP_CAPTION || "").trim();
const listOnly = process.argv.includes("--list-groups");

if (!fs.existsSync(path.join(AUTH_DIR, "creds.json"))) {
  console.error("ERROR: whatsapp_auth/creds.json not found. Run 'node whatsapp/wa_login.mjs' first.");
  process.exit(1);
}

if (!listOnly && !targetGroup) {
  console.error("ERROR: Missing --group or WHATSAPP_GROUP.");
  process.exit(1);
}

const timeout = setTimeout(() => {
  console.error("ERROR: WhatsApp send timed out after 60s.");
  process.exit(1);
}, 60000);

async function main() {
  const { state, saveCreds } = await useMultiFileAuthState(AUTH_DIR);
  const { version } = await fetchLatestBaileysVersion();

  const sock = makeWASocket({
    version,
    auth: state,
    logger: pino({ level: "silent" }),
    browser: ["LinkedInDailyBot", "Chrome", "124.0"],
    printQRInTerminal: false,
    syncFullHistory: false,
  });

  sock.ev.on("creds.update", saveCreds);

  sock.ev.on("connection.update", async (update) => {
    const { connection, lastDisconnect } = update;
    if (connection === "open") {
      try {
        await new Promise((r) => setTimeout(r, 1500));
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
        fs.writeFileSync(GROUPS_FILE, JSON.stringify(groups, null, 2), "utf-8");

        if (listOnly) {
          for (const g of groups) {
            console.log(`GROUP | ${g.id} | ${g.subject} | members=${g.size} | community=${g.isCommunity} | announce=${g.announce}`);
          }
          clearTimeout(timeout);
          sock.end(undefined);
          process.exit(0);
        }

        // Resolve target JID: direct JID, exact subject match, or case-insensitive substring match
        let target = null;
        if (targetGroup.endsWith("@g.us")) {
          target = groups.find((g) => g.id === targetGroup);
        }
        if (!target) {
          const lower = targetGroup.toLowerCase();
          // Prefer exact match (non-parent community container first if multiple share name)
          const exactMatches = groups.filter((g) => g.subject.toLowerCase() === lower);
          target = exactMatches.find((g) => !g.isCommunity) || exactMatches[0];
          if (!target) {
            const partialMatches = groups.filter((g) => g.subject.toLowerCase().includes(lower));
            target = partialMatches.find((g) => !g.isCommunity) || partialMatches[0];
          }
        }

        if (!target) {
          console.error(`ERROR: Group/Community '${targetGroup}' not found. Available groups:`);
          for (const g of groups) {
            console.error(`  - ${g.subject} (${g.id})`);
          }
          clearTimeout(timeout);
          sock.end(undefined);
          process.exit(1);
        }

        console.log(`TARGET_GROUP: ${target.subject} (${target.id})`);

        if (imagePath && fs.existsSync(imagePath)) {
          await sock.sendMessage(target.id, {
            image: fs.readFileSync(imagePath),
            caption: captionText,
          });
        } else {
          await sock.sendMessage(target.id, { text: captionText });
        }

        console.log("WA_SEND_SUCCESS");
        await new Promise((r) => setTimeout(r, 2000));
        clearTimeout(timeout);
        sock.end(undefined);
        process.exit(0);
      } catch (err) {
        console.error("WA_SEND_ERROR:", err);
        clearTimeout(timeout);
        sock.end(undefined);
        process.exit(1);
      }
    }

    if (connection === "close") {
      const code = lastDisconnect?.error?.output?.statusCode;
      if (code === DisconnectReason.loggedOut) {
        console.error("WA_LOGGED_OUT: Session expired or logged out. Re-scan QR.");
        clearTimeout(timeout);
        process.exit(1);
      }
    }
  });
}

main().catch((err) => {
  console.error("WA_SEND_FATAL:", err);
  process.exit(1);
});
