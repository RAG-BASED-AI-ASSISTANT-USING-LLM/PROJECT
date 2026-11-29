import { Icon } from './Icons';

interface StatCardProps {
  icon: string;
  label: string;
  value: string | number;
  subtext?: string;
  accentColor?: string;
  onClick?: () => void;
}

export default function StatCard({
  icon,
  label,
  value,
  subtext,
  accentColor,
  onClick,
}: StatCardProps) {
  return (
    <div
      className={`metric-card ${onClick ? 'clickable' : ''}`}
      onClick={onClick}
      style={accentColor ? ({ '--card-accent': accentColor } as any) : undefined}
    >
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <span className="metric-label">{label}</span>
        <div className="metric-icon-wrap">
          <Icon name={icon} size={18} />
        </div>
      </div>
      <b className="metric-value">{value}</b>
      {subtext && <small className="metric-subtext">{subtext}</small>}
    </div>
  );
}
