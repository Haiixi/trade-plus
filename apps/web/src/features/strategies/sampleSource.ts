/** Default up-bar PYTHON sample aligned with P2 smoke. */
export const SAMPLE_ON_BAR_SOURCE = `def on_bar(ctx):
    b = ctx["bar"]
    if float(b["close"]) > float(b["open"]):
        return {"side": "BUY", "strength": "1.0", "reason": "up-bar"}
    return {"side": "FLAT"}
`;
