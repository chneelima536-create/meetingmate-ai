import { Navigate } from 'react-router-dom';
import { useAuth } from '../../hooks/useAuth';

export default function PublicOnlyRoute({ children }) {
  const { isAuthenticated, initializing } = useAuth();

  if (!initializing && isAuthenticated) {
    return <Navigate to="/dashboard" replace />;
  }

  return children;
}
