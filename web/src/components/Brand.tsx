import logoMark from "../assets/logo-mark.svg";

const SIGHT_ON_DARK = "#8fb0ff"; // contrast on --brand-900; spec value, not a token

export function Brand({ size = 28, tone = "light", wordmark = true }: { size?: number; tone?: "light" | "dark"; wordmark?: boolean }) {
  if (!wordmark) return <img className="brand-mark" src={logoMark} alt="ViSight" width={size} height={size} />;
  return <span className={`brand brand-${tone}`} aria-label="ViSight" role="img" style={{ gap: Math.round(size * 0.3) }}>
    <img className="brand-mark" src={logoMark} alt="" width={size} height={size} />
    <span className="brand-word" style={{ fontSize: Math.round(size * 0.72) }} aria-hidden><span className="brand-vi">Vi</span><span className="brand-sight" style={tone === "dark" ? { color: SIGHT_ON_DARK } : undefined}>Sight</span></span>
  </span>;
}
