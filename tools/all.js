/* 工具注册总表（从 index.js 抽出来，避免主入口继续涨）。
 *
 * 顺序保持原样；peer_* 只在 multi_agent 开关打开（toolCtx.peer 存在）时注册。
 */
import { register as registerSerialTools } from './serial.js';
import { register as registerLoopbackTools } from './loopback.js';
import { register as registerNoteTools } from './notes.js';
import { register as registerProbeTools } from './probe.js';
import { register as registerControlTools } from './control.js';
import { register as registerDaemonTools } from './daemon.js';
import { register as registerGuardTools } from './guard.js';
import { register as registerWaitTools } from './wait.js';
import { register as registerRawTools } from './raw.js';
import { register as registerWebTools } from './web.js';
import { register as registerSceneTools } from './scene.js';
import { register as registerClockTools } from './clock.js';
import { register as registerKbTools } from './kb.js';
import { register as registerTapTools } from './tap.js';
import { register as registerLadderTools } from './ladder.js';
import { register as registerLiveTools } from './live.js';
import { register as registerSeqTools } from './seq.js';
import { register as registerDiffTools } from './diff.js';
import { register as registerHelpTools } from './help.js';
import { register as registerSceneCheckTools } from './scenecheck.js';
import { register as registerPeerTools } from './peer.js';

export function registerAll(toolCtx) {
  registerGuardTools(toolCtx);
  registerWaitTools(toolCtx);
  registerRawTools(toolCtx);
  registerSerialTools(toolCtx);
  registerLoopbackTools(toolCtx);
  registerNoteTools(toolCtx);
  registerProbeTools(toolCtx);
  registerControlTools(toolCtx);
  registerDaemonTools(toolCtx);
  registerWebTools(toolCtx);
  registerSceneTools(toolCtx);
  registerClockTools(toolCtx);
  registerKbTools(toolCtx);
  registerTapTools(toolCtx);
  registerLadderTools(toolCtx);
  registerLiveTools(toolCtx);
  registerSeqTools(toolCtx);
  registerDiffTools(toolCtx);
  registerHelpTools(toolCtx);
  registerSceneCheckTools(toolCtx);
  if (toolCtx && toolCtx.peer) registerPeerTools(toolCtx);
}
