const prepared = await preparePlatform();
if (!prepared.selected.ok) {
  await emitObservation({
    blocker: prepared.selected.blocker,
    gates: {
      authenticated: failedGate({ reason: 'page unavailable' }),
      draftIdentity: failedGate({ reason: 'page unavailable' }),
      video: failedGate({ reason: 'page unavailable' }),
    },
  });
} else if (typeof jacobResume !== 'undefined' && jacobResume && ['upload_start','upload','quarantine'].includes(phase)) {
  // Resume is metadata-only. Do not use any platform-specific CDP upload path.
  await emitObservation({blocker:typedBlocker('UPLOAD_STALLED',
    '原窗口未能证实上传完成。请先检查上传进度，续接不会再次选择视频。',
    {requiresUser:true}),gates:{}});
} else {
  const result = await runPlatformPhase();
  await emitObservation(result);
}
