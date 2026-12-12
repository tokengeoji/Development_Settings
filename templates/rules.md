<!-- devctl:v5 -->
Keep the native CLI and its trust decisions. Simple work stays here. If you received a
Dispatch, DEVCTL_WORKER, or a provider subtask, never delegate or run the router.
For complex multi-stage or independent work, unless the user declines delegation,
use the devctl-routing skill before working. devctl is the sole controller. Do not
also start agents through another tool. Respect user model and budget choices.
<!-- /devctl:v5 -->
