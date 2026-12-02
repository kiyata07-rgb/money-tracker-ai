import { timingSafeEqual } from "crypto";

interface RailwayWebhookPayload {
  type?: string;
  severity?: string;
  timestamp?: string;
  details?: {
    id?: string;
    status?: string;
    source?: string;
    branch?: string;
    commitHash?: string;
    commitAuthor?: string;
    commitMessage?: string;
    reason?: string;
    message?: string;
  };
  resource?: {
    workspace?: { id?: string; name?: string };
    project?: { id?: string; name?: string };
    environment?: { id?: string; name?: string; isEphemeral?: boolean };
    service?: { id?: string; name?: string };
    deployment?: { id?: string };
  };
}

const LINE_PUSH_URL = "https://api.line.me/v2/bot/message/push";

function safeEqual(a: string, b: string): boolean {
  const bufA = Buffer.from(a);
  const bufB = Buffer.from(b);
  if (bufA.length !== bufB.length) return false;
  return timingSafeEqual(bufA, bufB);
}

function formatBangkokTime(iso?: string): string {
  const d = iso ? new Date(iso) : new Date();
  if (Number.isNaN(d.getTime())) return new Date().toLocaleString("th-TH", { timeZone: "Asia/Bangkok" });
  return d.toLocaleString("th-TH", {
    timeZone: "Asia/Bangkok",
    year: "numeric",
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  }) + " น.";
}

function isTargetService(payload: RailwayWebhookPayload): boolean {
  const targetId = (Bun.env.TARGET_SERVICE_ID || "").trim();
  const targetName = (Bun.env.TARGET_SERVICE_NAME || "money-tracker").trim().toLowerCase();
  const svcId = (payload.resource?.service?.id || "").trim();
  const svcName = (payload.resource?.service?.name || "").trim().toLowerCase();

  // Monitor/Volume alerts might carry service info or project-level info
  if (!svcId && !svcName) return true;
  if (targetId && svcId === targetId) return true;
  if (targetName && svcName === targetName) return true;
  return false;
}

function buildLineAlertText(payload: RailwayWebhookPayload): string | null {
  const eventType = payload.type || "";
  const serviceName = payload.resource?.service?.name || Bun.env.TARGET_SERVICE_NAME || "money-tracker";
  const envName = payload.resource?.environment?.name || "production";
  const deploymentId = payload.resource?.deployment?.id || payload.details?.id || "-";
  const projectId = payload.resource?.project?.id || "";
  const serviceId = payload.resource?.service?.id || Bun.env.TARGET_SERVICE_ID || "";
  const timeStr = formatBangkokTime(payload.timestamp);
  const commitMsg = payload.details?.commitMessage ? `\n• ข้อความ: ${payload.details.commitMessage.slice(0, 120)}` : "";
  const branchInfo = payload.details?.branch ? ` (${payload.details.branch})` : "";
  const reasonInfo = payload.details?.reason || payload.details?.message
    ? `\n• สาเหตุ: ${(payload.details?.reason || payload.details?.message || "").slice(0, 180)}`
    : "";

  const railwayUrl = projectId && serviceId
    ? `https://railway.com/project/${projectId}/service/${serviceId}`
    : "https://railway.com";
  const dashboardUrl = Bun.env.DASHBOARD_URL || "https://money-tracker-production-b502.up.railway.app/dashboard";

  switch (eventType) {
    case "Deployment.deployed":
    case "Deployment.redeployed":
      return (
        `🚀 Deploy สำเร็จ! (${serviceName})\n\n` +
        `• สถานะ: ออนไลน์พร้อมใช้งาน (${eventType})\n` +
        `• Environment: ${envName}${branchInfo}\n` +
        `• Deployment ID: ${deploymentId}${commitMsg}\n` +
        `• เวลา: ${timeStr}\n\n` +
        `🔗 เปิดแดชบอร์ด: ${dashboardUrl}`
      );

    case "Deployment.failed":
      return (
        `❌ แจ้งเตือน Deploy ไม่สำเร็จ! (${serviceName})\n\n` +
        `• เหตุการณ์: ${eventType}\n` +
        `• Environment: ${envName}${branchInfo}\n` +
        `• Deployment ID: ${deploymentId}${commitMsg}${reasonInfo}\n` +
        `• เวลา: ${timeStr}\n\n` +
        `🛠️ ตรวจสอบ Build Log: ${railwayUrl}`
      );

    case "Deployment.crashed":
    case "Deployment.oom_killed":
      return (
        `💥 แจ้งเตือนฉุกเฉิน: Server ล่ม / Crash (${serviceName})\n\n` +
        `• อาการ: ${eventType === "Deployment.oom_killed" ? "หน่วยความจำเต็ม (OOM Killed)" : "Process หยุดทำงาน (Crashed)"}\n` +
        `• Environment: ${envName}\n` +
        `• Deployment ID: ${deploymentId}${reasonInfo}\n` +
        `• เวลา: ${timeStr}\n\n` +
        `🛠️ ตรวจสอบ Runtime Log: ${railwayUrl}`
      );

    case "Monitor.triggered":
      return (
        `🔴 แจ้งเตือน Railway Monitor: ระบบผิดปกติ (${serviceName})\n\n` +
        `• Environment: ${envName}\n` +
        `• ระดับความรุนแรง: ${payload.severity || "CRITICAL"}${reasonInfo}\n` +
        `• เวลา: ${timeStr}\n\n` +
        `🛠️ ตรวจสอบที่ Railway: ${railwayUrl}`
      );

    case "Monitor.resolved":
      return (
        `🟢 Railway Monitor: ระบบกลับมาปกติ (${serviceName})\n\n` +
        `• Environment: ${envName}\n` +
        `• เวลา: ${timeStr}\n` +
        `🔗 แดชบอร์ด: ${dashboardUrl}`
      );

    case "VolumeAlert.triggered":
      return (
        `💾 แจ้งเตือนพื้นที่จัดเก็บ Volume ใกล้เต็ม (${serviceName})\n\n` +
        `• Environment: ${envName}${reasonInfo}\n` +
        `• เวลา: ${timeStr}\n` +
        `🛠️ จัดการ Volume: ${railwayUrl}`
      );

    default:
      return null;
  }
}

async function sendLinePush(text: string): Promise<{ ok: boolean; status?: number; error?: string }> {
  const token = (Bun.env.LINE_CHANNEL_ACCESS_TOKEN || "").trim();
  const adminId = (Bun.env.LINE_ADMIN_USER_ID || "").trim();
  if (!token || !adminId) {
    return { ok: false, error: "LINE_CHANNEL_ACCESS_TOKEN or LINE_ADMIN_USER_ID missing" };
  }

  const resp = await fetch(LINE_PUSH_URL, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${token}`,
    },
    body: JSON.stringify({
      to: adminId,
      messages: [{ type: "text", text }],
    }),
  });

  if (!resp.ok) {
    const errBody = await resp.text();
    return { ok: false, status: resp.status, error: errBody };
  }
  return { ok: true, status: resp.status };
}

const port = Number(Bun.env.PORT || 3000);

Bun.serve({
  port,
  async fetch(req: Request): Promise<Response> {
    const url = new URL(req.url);

    if (req.method === "GET" && (url.pathname === "/" || url.pathname === "/health")) {
      return Response.json({ ok: true, service: "money-tracker-webhook" });
    }

    if (req.method === "POST" && url.pathname.startsWith("/webhook")) {
      const configuredSecret = (Bun.env.WATCHDOG_WEBHOOK_SECRET || "").trim();
      if (!configuredSecret) {
        return Response.json({ ok: false, error: "Webhook secret not configured" }, { status: 503 });
      }

      const pathSecret = url.pathname.startsWith("/webhook/") ? url.pathname.slice("/webhook/".length) : "";
      const headerSecret = req.headers.get("x-webhook-secret") || "";
      const candidate = pathSecret || headerSecret;
      if (!candidate || !safeEqual(candidate, configuredSecret)) {
        return Response.json({ ok: false, error: "Unauthorized" }, { status: 401 });
      }

      let payload: RailwayWebhookPayload;
      try {
        payload = (await req.json()) as RailwayWebhookPayload;
      } catch {
        return Response.json({ ok: false, error: "Invalid JSON" }, { status: 400 });
      }

      const eventType = payload.type || "unknown";
      // Respond cleanly to synthetic Railway test-webhook probes without spamming unless match
      if (!isTargetService(payload)) {
        return Response.json({
          ok: true,
          forwarded: false,
          reason: "ignored_other_service",
          service: payload.resource?.service?.name || null,
          event: eventType,
        });
      }

      const alertText = buildLineAlertText(payload);
      if (!alertText) {
        return Response.json({ ok: true, forwarded: false, reason: "unhandled_event_type", event: eventType });
      }

      const pushRes = await sendLinePush(alertText);
      if (!pushRes.ok) {
        console.error("Failed LINE push:", pushRes);
        return Response.json({ ok: false, forwarded: false, error: pushRes.error }, { status: 502 });
      }

      return Response.json({ ok: true, forwarded: true, event: eventType });
    }

    return Response.json({ ok: false, error: "Not found" }, { status: 404 });
  },
});

console.log(`money-tracker-webhook listening on port ${port}`);
