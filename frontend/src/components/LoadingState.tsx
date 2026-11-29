import { Icon } from './Icons';

interface LoadingStateProps {
  message?: string;
  subtext?: string;
}

export default function LoadingState({
  message = 'Loading...',
  subtext = 'Fetching verified academic data from KTU database',
}: LoadingStateProps) {
  return (
    <div className="loading-state-box">
      <div className="loading-spinner-wrap">
        <Icon name="sparkles" size={26} className="spin-icon" />
      </div>
      <h4>{message}</h4>
      <p>{subtext}</p>
    </div>
  );
}
