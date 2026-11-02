/**
 * 预估时间文案。
 *
 * 只给范围不给秒数：页面上每两秒变一次的数字会变成倒计时，用户盯着看反而焦虑，
 * 而且估得准不准一目了然。后端给的是区间，这里换成「约 4–6 分钟」这种说法。
 */
export function describeEta(range?: [number, number] | null): string {
  if (!range) return "";
  const [low, high] = range;
  if (high < 90) return "预计还需 1 分钟左右";
  const lowMin = Math.max(1, Math.round(low / 60));
  const highMin = Math.max(lowMin + 1, Math.round(high / 60));
  if (highMin >= 60) {
    const hours = Math.max(1, Math.round(lowMin / 60));
    return `预计还需约 ${hours} 小时左右`;
  }
  return `预计还需约 ${lowMin}–${highMin} 分钟`;
}

/** 列表里用短一点的说法，不带「预计还需」。 */
export function etaShort(range?: [number, number] | null): string {
  const text = describeEta(range);
  return text.replace("预计还需约 ", "约 ").replace("预计还需 ", "");
}
