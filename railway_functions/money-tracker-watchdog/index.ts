import { SQL } from "bun";

const LINE_PUSH_URL = "https://api.line.me/v2/bot/message/push";
const ALERT_KEY = "watchdog:money-tracker";
const REPEAT_DOWN_ALERT_MINUTES = 60;

interface ProbeResult {
  ok: boolean;
  healthStatus: number;
  dashboardStatus: number;
  reason: string;
}

function formatBangkokNow(): string {
  return (
    new Date().toLocaleString("th-TH", {
      timeZone: "Asia/Bangkok",
      year: "numeric",
      month: "short",
      day: "numeric",
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
      hour12: false,
    }) + " น."
  );
}

function normalizePgUrl(raw?: string): string {
  if (!raw) return "";
  return raw
    .trim()
    .replace(/^postgresql\+[^:]+:\/\//i, "postgresql://")
    .replace(/([?&])ssl=require\b/i, "$1sslmode=require");
}

async function fetchWithTimeout(url: string, timeoutMs = 10000): Promise<Response> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    return await fetch(url, {
      method: "GET",
      signal: controller.signal,
      headers: { "User-Agent": "money-tracker-watchdog/1.0" },
    });
  } finally {
    clearTimeout(timer);
  }
}

async function probeOnce(baseUrl: string): Promise<ProbeResult> {
  let healthStatus = 0;
  let dashboardStatus = 0;
  const issues: string[] = [];

  try {
    const res = await fetchWithTimeout(`${baseUrl}/api/health`, 10000);
    healthStatus = res.status;
    if (res.status !== 200) {
      issues.push(`/api/health ตอบ HTTP ${res.status}`);
    } else {
      const json = (await res.json()) as { status?: string; database_connected?: boolean };
      if (json.status !== "healthy" || json.database_connected === false) {
        issues.push(`สถานะระบบผิดปกติ (${json.status || "unknown"}, db=${String(json.database_connected)})`);
      }
    }
  } catch (err) {
    issues.push(`เชื่อมต่อ /api/health ไม่ได้ (${err instanceof Error ? err.message : String(err)})`);
  }

  try {
    const dashRes = await fetchWithTimeout(`${baseUrl}/dashboard`, 10000);
    dashboardStatus = dashRes.status;
    if (dashRes.status !== 200) {
      issues.push(`/dashboard ตอบ HTTP ${dashRes.status}`);
    } else {
      const html = await dashRes.text();
      if (!html.includes("Money Tracker")) {
        issues.push(`/dashboard แสดงผล HTML ไม่สมบูรณ์`);
      }
    }
  } catch (err) {
    issues.push(`เข้าเว็บ Dashboard ไม่ได้ (${err instanceof Error ? err.message : String(err)})`);
  }

  return {
    ok: issues.length === 0,
    healthStatus,
    dashboardStatus,
    reason: issues.join(" | "),
  };
}

async function probeWithRetry(baseUrl: string): Promise<ProbeResult> {
  const first = await probeOnce(baseUrl);
  if (first.ok) return first;
  // Wait 4s and retry once so brief zero-downtime deploy switches do not trigger false alarms
  await Bun.sleep(4000);
  return await probeOnce(baseUrl);
}

async function sendLinePush(text: string): Promise<void> {
  const token = (Bun.env.LINE_CHANNEL_ACCESS_TOKEN || "").trim();
  const adminId = (Bun.env.LINE_ADMIN_USER_ID || "").trim();
  if (!token || !adminId) {
    console.warn("LINE credentials missing; alert skipped.");
    return;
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
    console.error("LINE push error:", resp.status, await resp.text());
  }
}

async function main() {
  const baseUrl = (Bun.env.TARGET_BASE_URL || "https://money-tracker-production-b502.up.railway.app").replace(/\/$/, "");
  const dbUrl = normalizePgUrl(Bun.env.DATABASE_URL);
  const projectId = (Bun.env.RAILWAY_PROJECT_ID || "").trim();
  const targetSvcId = (Bun.env.TARGET_SERVICE_ID || "").trim();
  const railwayUrl =
    projectId && targetSvcId
      ? `https://railway.com/project/${projectId}/service/${targetSvcId}`
      : "https://railway.com";

  const probe = await probeWithRetry(baseUrl);
  const now = new Date();
  const timeStr = formatBangkokNow();

  if (!dbUrl) {
    if (!probe.ok) {
      await sendLinePush(
        `🔴 แจ้งเตือน Server / Dashboard มีปัญหา!\n\n` +
          `• URL: ${baseUrl}\n` +
          `• อาการ: ${probe.reason}\n` +
          `• เวลา: ${timeStr}\n` +
          `🛠️ ตรวจสอบ Railway: ${railwayUrl}`
      );
    }
    return;
  }

  const sql = new SQL(dbUrl);
  try {
    await sql`
      CREATE TABLE IF NOT EXISTS system_alert_states (
        alert_key VARCHAR(120) PRIMARY KEY,
        status VARCHAR(50) NOT NULL DEFAULT 'ok',
        last_value VARCHAR(255),
        fail_count INTEGER NOT NULL DEFAULT 0,
        last_alert_at TIMESTAMPTZ,
        updated_at TIMESTAMPTZ DEFAULT NOW()
      )
    `;

    const rows = await sql`
      SELECT status, fail_count, last_alert_at
      FROM system_alert_states
      WHERE alert_key = ${ALERT_KEY}
      LIMIT 1
    `;
    const prev = rows[0] as { status?: string; fail_count?: number; last_alert_at?: Date | string | null } | undefined;
    const prevStatus = prev?.status || "ok";
    const prevFailCount = Number(prev?.fail_count || 0);
    const lastAlertMs = prev?.last_alert_at ? new Date(prev.last_alert_at).getTime() : 0;

    if (!probe.ok) {
      const minutesSinceAlert = lastAlertMs > 0 ? (now.getTime() - lastAlertMs) / 60000 : Infinity;
      const shouldAlert = prevStatus !== "down" || minutesSinceAlert >= REPEAT_DOWN_ALERT_MINUTES;
      const newFailCount = prevFailCount + 1;
      const nextAlertAt = shouldAlert
        ? now
        : prev?.last_alert_at
          ? new Date(prev.last_alert_at)
          : now;

      await sql`
        INSERT INTO system_alert_states (alert_key, status, last_value, fail_count, last_alert_at, updated_at)
        VALUES (${ALERT_KEY}, 'down', ${probe.reason.slice(0, 250)}, ${newFailCount}, ${nextAlertAt}, ${now})
        ON CONFLICT (alert_key) DO UPDATE SET
          status = 'down',
          last_value = EXCLUDED.last_value,
          fail_count = EXCLUDED.fail_count,
          last_alert_at = EXCLUDED.last_alert_at,
          updated_at = ${now}
      `;

      if (shouldAlert) {
        const prefix = prevStatus === "down" ? "🔴 แจ้งเตือนซ้ำ: Server ยังไม่กลับมาปกติ" : "🔴 แจ้งเตือนฉุกเฉิน: Server / Dashboard เข้าไม่ได้!";
        await sendLinePush(
          `${prefix}\n\n` +
            `• URL: ${baseUrl}\n` +
            `• อาการ: ${probe.reason}\n` +
            `• เวลา: ${timeStr}\n\n` +
            `🛠️ ตรวจสอบ Railway: ${railwayUrl}`
        );
      }
      console.log(`Probe DOWN (${probe.reason}), alerted=${shouldAlert}`);
    } else {
      if (prevStatus === "down") {
        const downMins = lastAlertMs > 0 ? Math.max(1, Math.round((now.getTime() - lastAlertMs) / 60000)) : 0;
        await sql`
          UPDATE system_alert_states
          SET status = 'ok', last_value = 'healthy', fail_count = 0, last_alert_at = ${now}, updated_at = ${now}
          WHERE alert_key = ${ALERT_KEY}
        `;
        await sendLinePush(
          `🟢 กู้คืนสำเร็จ: Server และ Dashboard กลับมาใช้งานได้ปกติแล้ว!\n\n` +
            `• URL: ${baseUrl}\n` +
            `• ระยะเวลาขัดข้องโดยประมาณ: ${downMins > 0 ? `${downMins} นาที` : "ชั่วคราว"}\n` +
            `• เวลา: ${timeStr}`
        );
      } else {
        await sql`
          INSERT INTO system_alert_states (alert_key, status, last_value, fail_count, updated_at)
          VALUES (${ALERT_KEY}, 'ok', 'healthy', 0, ${now})
          ON CONFLICT (alert_key) DO UPDATE SET
            status = 'ok',
            last_value = 'healthy',
            fail_count = 0,
            updated_at = ${now}
        `;
      }
      console.log(`Probe OK (health=${probe.healthStatus}, dashboard=${probe.dashboardStatus})`);
    }
  } catch (dbErr) {
    console.error("Watchdog DB error:", dbErr);
    if (!probe.ok) {
      // Throttle fallback notification when DB itself is unreachable (max once per 30 mins)
      const mins = now.getUTCMinutes();
      if (mins < 5 || (mins >= 30 && mins < 35)) {
        await sendLinePush(
          `🔴 แจ้งเตือนฉุกเฉิน: Server และฐานข้อมูลมีปัญหา!\n\n` +
            `• อาการเว็บ: ${probe.reason}\n` +
            `• ฐานข้อมูล: ไม่สามารถเชื่อมต่อได้\n` +
            `• เวลา: ${timeStr}\n\n` +
            `🛠️ ตรวจสอบ Railway: ${railwayUrl}`
        );
      }
    }
  } finally {
    await sql.close();
  }
}

await main();
