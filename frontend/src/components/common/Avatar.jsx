import { useState } from 'react';
import { resolveMediaUrl } from '../../services/api';

function getInitials(name = '') {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) return 'MM';
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return `${parts[0][0]}${parts[parts.length - 1][0]}`.toUpperCase();
}

const SIZE_CLASSES = {
  sm: 'h-8 w-8 text-xs',
  md: 'h-10 w-10 text-sm',
  lg: 'h-16 w-16 text-lg',
  xl: 'h-20 w-20 text-xl',
};

export default function Avatar({ user, size = 'md', className = '' }) {
  const [imgError, setImgError] = useState(false);
  const resolvedUrl = resolveMediaUrl(user?.avatar_url);
  const sizeClass = SIZE_CLASSES[size] || SIZE_CLASSES.md;

  if (resolvedUrl && !imgError) {
    return (
      <img
        src={resolvedUrl}
        alt={user?.full_name || 'User avatar'}
        onError={() => setImgError(true)}
        className={`${sizeClass} shrink-0 rounded-full border border-slate-700/80 object-cover ${className}`}
      />
    );
  }

  return (
    <div
      className={`${sizeClass} flex shrink-0 items-center justify-center rounded-full border border-violet-500/30 bg-gradient-to-br from-violet-600/80 to-blue-600/80 font-semibold text-white shadow-inner ${className}`}
    >
      {getInitials(user?.full_name)}
    </div>
  );
}
