/** Split assistant text into visible answer + collapsible process (tools / DSML / think). */

export type AssistantParts = {
  answer: string;
  process: string | null;
  processLabel: string;
};

const PROCESS_MARKER = /<!--tp-process\n([\s\S]*?)\n-->/;
const THINK = /<think>([\s\S]*?)<\/think>/gi;
/** |DSML| / ｜DSML｜ / ||DSML|| with optional spaces */
const DSML_TOKEN = '(?:[｜|]*\\s*)DSML(?:\\s*[｜|]*)';
const DSML_BLOCK = new RegExp(
  `<${DSML_TOKEN}tool_calls>[\\s\\S]*?<\\/${DSML_TOKEN}tool_calls>`,
  'gi',
);
const DSML_INVOKE = new RegExp(
  `<${DSML_TOKEN}invoke\\s+name="([^"]+)"[\\s\\S]*?(?=<${DSML_TOKEN}invoke|$)`,
  'gi',
);

export function splitAssistantContent(raw: string): AssistantParts {
  if (!raw) {
    return { answer: '', process: null, processLabel: '过程' };
  }

  const processParts: string[] = [];
  let text = raw;

  const marker = text.match(PROCESS_MARKER);
  if (marker) {
    processParts.push(marker[1].trim());
    text = text.replace(PROCESS_MARKER, '').trim();
  }

  const thinks: string[] = [];
  text = text.replace(THINK, (_, body: string) => {
    const t = body.trim();
    if (t) thinks.push(t);
    return '';
  });
  if (thinks.length) {
    processParts.push(thinks.join('\n\n'));
  }

  const dsmlChunks: string[] = [];
  text = text.replace(DSML_BLOCK, (m) => {
    dsmlChunks.push(m.trim());
    return '';
  });
  text = text.replace(DSML_INVOKE, (m) => {
    dsmlChunks.push(m.trim());
    return '';
  });
  text = text.replace(new RegExp(`</?[^<>]*DSML[^<>]*>`, 'gi'), '');

  // Nuclear: leftover DSML / invoke scaffolding never belongs in the answer bubble.
  const junkAt = findToolJunkIndex(text);
  if (junkAt >= 0) {
    const junk = text.slice(junkAt).trim();
    if (junk) dsmlChunks.push(junk);
    text = text.slice(0, junkAt).trim();
  }

  if (dsmlChunks.length) {
    processParts.push(dsmlChunks.join('\n\n'));
  }

  text = text
    .replace(/[ \t]+\n/g, '\n')
    .replace(/\n{3,}/g, '\n\n')
    .trim();

  const process = processParts.length ? processParts.join('\n\n---\n\n') : null;
  const toolCount = countTools(process);
  const hasThought = !!process && /思考\s*#/.test(process);
  const processLabel = hasThought
    ? toolCount > 0
      ? `思考过程 · ${toolCount} 个工具`
      : '思考过程'
    : toolCount > 0
      ? `已调用 ${toolCount} 个工具`
      : process
        ? '思考过程'
        : '过程';

  return {
    answer: text || (process ? '已获取工具结果，详见下方过程。' : ''),
    process,
    processLabel,
  };
}

function findToolJunkIndex(text: string): number {
  const lower = text.toLowerCase();
  const markers = ['dsml', 'invoke name=', 'tool_calls', '<|'];
  let best = -1;
  for (const m of markers) {
    const i = lower.indexOf(m);
    if (i < 0) continue;
    const tagStart = text.lastIndexOf('<', i);
    const cut = tagStart >= 0 ? tagStart : i;
    if (best < 0 || cut < best) best = cut;
  }
  return best;
}

function countTools(process: string | null): number {
  if (!process) return 0;
  const fromFooter = process.match(/^(完成|失败)\s+\S+/gm);
  if (fromFooter?.length) return fromFooter.length;
  const invokes = process.match(/invoke\s+name="/gi);
  return invokes?.length ?? 0;
}
