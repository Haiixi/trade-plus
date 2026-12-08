/**
 * 测试连接识别（需求 §15.7 R7）：
 * 自动化测试 / 冒烟脚本留下的交易所连接，名称以约定前缀开头，与真实连接混在一起，
 * 用户分不清也删不干净。这里提供与后端清理脚本
 * `tradepulse-bootstrap/scripts/cleanup_test_data.sh` 默认前缀一致的纯函数判定。
 *
 * 匹配口径与后端一致：「开头锚定 + 大小写不敏感」（SQL 里 ~* 对应正则 i 标志），
 * 即 `^(e2e-|chart-ref-|test|smoke-|pytest-)`。前缀后不锚定结尾：
 * `test-okx`、`testing-key` 都算测试连接；`my-test-conn`（test 不在开头）不算。
 * 例外：前端在这一处比后端脚本更严，`testnet / test-net / test_net / test net`
 * 开头视为真实测试网连接（原因见下方 TESTNET_LABEL_RE 处注释）。
 */

/** 与 cleanup_test_data.sh 的 TEST_DATA_PREFIXES 默认值保持一致（有单测守护）。 */
export const TEST_CONNECTION_PREFIXES = ['e2e-', 'chart-ref-', 'test', 'smoke-', 'pytest-'];

const TEST_CONNECTION_RE = new RegExp(`^(${TEST_CONNECTION_PREFIXES.join('|')})`, 'i');

// 前端在这一处比后端脚本更严：testnet / test-net / test_net / test net 开头是真实测试网
// 连接的常见命名，批量删除入口面对的是用户，宁可漏标不可误删，先排除再走前缀匹配。
const TESTNET_LABEL_RE = /^test[-_ ]?net/i;

/** label 以任一测试前缀开头（大小写不敏感）→ 测试连接；空值或 testnet 形态命名 → 真实连接。 */
export function isTestConnectionLabel(label: string | null | undefined): boolean {
  if (!label) return false;
  if (TESTNET_LABEL_RE.test(label)) return false;
  return TEST_CONNECTION_RE.test(label);
}
