/**
 * Orion — Firebase Cloud Functions Backend
 *
 * Exposes HTTPS endpoints for Orion health, conversation/task sync,
 * and Firestore triggers for task completion notifications.
 */
const { onRequest } = require("firebase-functions/v2/https");
const { onDocumentWritten } = require("firebase-functions/v2/firestore");
const admin = require("firebase-admin");

admin.initializeApp();
const db = admin.firestore();

exports.orionHealth = onRequest({ cors: true }, (req, res) => {
  res.json({
    ok: true,
    service: "orion-firebase",
    timestamp: new Date().toISOString(),
  });
});

exports.orionSyncTask = onRequest({ cors: true }, async (req, res) => {
  if (req.method !== "POST") {
    return res.status(405).json({ ok: false, error: "POST required" });
  }
  const body = req.body || {};
  const tid = String(body.id || "").trim();
  if (!tid) {
    return res.status(400).json({ ok: false, error: "task id required" });
  }
  await db.collection("orion_tasks").doc(tid).set(
    {
      ...body,
      syncedAt: admin.firestore.FieldValue.serverTimestamp(),
    },
    { merge: true }
  );
  return res.json({ ok: true, id: tid });
});

exports.onOrionTaskUpdated = onDocumentWritten("orion_tasks/{taskId}", async (event) => {
  const after = event.data && event.data.after ? event.data.after.data() : null;
  if (!after) return;
  if (after.status === "completed" || after.status === "failed") {
    await db.collection("orion_audit_log").add({
      taskId: event.params.taskId,
      status: after.status,
      title: after.title || "",
      recordedAt: admin.firestore.FieldValue.serverTimestamp(),
    });
  }
});
