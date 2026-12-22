package xds

import (
	"slices"

	"github.com/prometheus/client_golang/prometheus"
	"github.com/prometheus/client_golang/prometheus/promauto"
)

var (
	streamsActive = promauto.NewGauge(prometheus.GaugeOpts{
		Name: "stoa_xds_streams_active",
		Help: "Number of active xDS ADS streams.",
	})
	responsesTotal = promauto.NewCounterVec(prometheus.CounterOpts{
		Name: "stoa_xds_responses_total",
		Help: "Total xDS responses acknowledged or rejected by nodes.",
	}, []string{"type_url", "result"})
	snapshotUpdatesTotal = promauto.NewCounter(prometheus.CounterOpts{
		Name: "stoa_xds_snapshot_updates_total",
		Help: "Total xDS snapshot update attempts, including failures.",
	})
)

// Bound label cardinality even if a node supplies an arbitrary type URL.
func metricTypeURL(typeURL string) string {
	if slices.Contains(snapshotTypes, typeURL) {
		return typeURL
	}
	return "other"
}
