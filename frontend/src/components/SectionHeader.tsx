import { ChevronRight } from 'lucide-react';
import { Link } from 'react-router-dom';
export default function SectionHeader({ title, subtitle, to }: { title: string; subtitle?: string; to?: string }) { return <div className="section-header"><div><h2>{title}</h2>{subtitle && <p>{subtitle}</p>}</div>{to && <Link to={to} className="view-all">View All <ChevronRight size={17}/></Link>}</div> }
