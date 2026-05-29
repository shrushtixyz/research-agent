import React, { useEffect, useState } from 'react';
import { useParams, Link } from 'react-router-dom';
import axios from 'axios';
import StockCard from '../components/StockCard';

const API_URL = process.env.REACT_APP_API_URL || 'http://localhost:8000/api';

function SectorView() {
  const { sector } = useParams();
  const [sectorData, setSectorData] = useState(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    const load = async () => {
      try {
        const res = await axios.get(`${API_URL}/sector/${sector}`);
        setSectorData(res.data);
      } catch (e) {
        console.error(e);
      } finally {
        setLoading(false);
      }
    };
    load();
  }, [sector]);

  if (loading) return <div className="dashboard loading">Loading sector…</div>;
  if (!sectorData) return <div className="dashboard error">Sector not found</div>;

  const tickers = sectorData.tickers || [];

  return (
    <div className="dashboard">
      <header className="dashboard-header">
        <Link to="/" className="back-link">← Dashboard</Link>
        <h1>{sectorData.sector?.replace(/_/g, ' ')}</h1>
      </header>
      <div className="stocks-grid sector-only">
        {tickers.map((ticker) => {
          const row = sectorData.data?.[ticker] || {};
          return (
            <StockCard
              key={ticker}
              ticker={ticker}
              priceData={row.price}
              technicalData={row.technical}
              signals={row.signals}
            />
          );
        })}
      </div>
    </div>
  );
}

export default SectorView;
