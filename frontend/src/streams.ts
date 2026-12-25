// rolling mean to tame GPS pace noise
export function smooth(v: (number | null)[], w = 5) {
  return v.map((_, i) => {
    const win = v.slice(Math.max(0, i - w), i + w + 1).filter((x): x is number => x != null && x > 0)
    return win.length ? win.reduce((a, b) => a + b, 0) / win.length : null
  })
}
