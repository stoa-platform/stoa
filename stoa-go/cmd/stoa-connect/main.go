package main

import (
	"context"
	"errors"
	"fmt"
	"log"
	"net"
	"net/http"
	"os"
	"os/signal"
	"strings"
	"sync"
	"syscall"
	"time"

	"github.com/stoa-platform/stoa-go/internal/connect"
	"github.com/stoa-platform/stoa-go/internal/connect/telemetry"
	"github.com/stoa-platform/stoa-go/internal/xds"
	"github.com/stoa-platform/stoa-go/pkg/config"
	"go.opentelemetry.io/contrib/instrumentation/net/http/otelhttp"
)

// Version and Commit are set via ldflags at build time.
var (
	Version = "dev"
	Commit  = "none"
)

func main() {
	agentCfg := connect.ConfigFromEnv(Version)
	telemetry.ConfigureStructuredLogging(telemetry.LogConfigFromEnv(Version, agentCfg.InstanceName, agentCfg.Environment))

	cfg, err := config.Load()
	if err != nil {
		log.Printf("warning: could not load config: %v", err)
	} else {
		stoaCtx, ctxErr := cfg.GetCurrentContext()
		if ctxErr == nil && stoaCtx != nil {
			log.Printf("using context %q (server: %s)", cfg.CurrentContext, stoaCtx.Context.Server)
		}
	}

	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGINT, syscall.SIGTERM)
	defer stop()
	if err := run(ctx, agentCfg, net.Listen); err != nil {
		log.Fatal(err)
	}
}

// run owns all listeners and workers, including on partial startup failure.
func run(parent context.Context, cfg connect.Config, listen listenFunc) error {
	port := os.Getenv("STOA_CONNECT_PORT")
	if port == "" {
		port = "8090"
	}
	webhookAddr, secret := os.Getenv("STOA_WEBHOOK_ADDR"), os.Getenv("STOA_WEBHOOK_SECRET")
	if webhookAddr != "" && strings.TrimSpace(secret) == "" {
		return errors.New("STOA_WEBHOOK_SECRET required with STOA_WEBHOOK_ADDR")
	}

	ctx, cancel := context.WithCancel(parent)
	defer cancel()
	if cfg.HeartbeatInterval <= 0 {
		cfg.HeartbeatInterval = 30 * time.Second
	}
	agent := connect.New(cfg)
	tracer, flush, err := telemetry.Init(ctx, telemetry.ConfigFromEnv(Version, cfg.InstanceName, cfg.Environment))
	if err != nil {
		log.Printf("warning: OTel init failed: %v", err)
	} else {
		agent.SetTracer(tracer)
		defer func() {
			timeout, stop := context.WithTimeout(context.Background(), 5*time.Second)
			defer stop()
			if err := flush(timeout); err != nil {
				log.Printf("OTel shutdown error: %v", err)
			}
		}()
	}

	dcfg := connect.DiscoveryConfigFromEnv()
	standalone := cfg.ControlPlaneURL == "" && cfg.GatewayAPIKey == ""
	var ads *xds.Server
	var adsDone <-chan struct{}
	if strings.EqualFold(dcfg.GatewayType, "envoy") {
		ads, err = startEnvoy(ctx, listen)
		if err != nil {
			return fmt.Errorf("envoy setup: %w", err)
		}
		adsDone = ads.Done()
		defer func() { ads.Close(); <-adsDone }()
		dcfg.EnvoyServer = ads
		if dcfg.GatewayAdminURL == "" {
			dcfg.GatewayAdminURL = "envoy"
		}
		if standalone {
			if _, err := ads.Update(ctx, nil); err != nil {
				return fmt.Errorf("standalone snapshot: %w", err)
			}
		}
	}

	var workers sync.WaitGroup
	var servers []*http.Server
	failures := make(chan error, 2)
	startHTTP := func(addr, name string, handler http.Handler) error {
		l, err := listen("tcp", addr)
		if err != nil {
			return fmt.Errorf("listen %s: %w", addr, err)
		}
		srv := &http.Server{Handler: otelhttp.NewHandler(handler, name), ReadHeaderTimeout: 10 * time.Second, ReadTimeout: 15 * time.Second}
		servers = append(servers, srv)
		workers.Go(func() {
			if err := srv.Serve(l); err != nil && !errors.Is(err, http.ErrServerClosed) {
				failures <- err
			}
		})
		log.Printf("%s listening on %s", name, addr)
		return nil
	}
	defer func() {
		cancel()
		timeout, stop := context.WithTimeout(context.Background(), 5*time.Second)
		defer stop()
		for _, srv := range servers {
			if err := srv.Shutdown(timeout); err != nil {
				log.Printf("HTTP shutdown: %v", err)
				_ = srv.Close()
			}
		}
		workers.Wait()
		agent.Wait()
	}()
	if err := startHTTP(":"+port, "stoa-connect.http", adminHandler(agent, standalone, ads)); err != nil {
		return err
	}
	if webhookAddr != "" {
		logger := telemetry.NewStructuredLogger(telemetry.LogConfigFromEnv(Version, cfg.InstanceName, cfg.Environment))
		if err := startHTTP(webhookAddr, "stoa-connect.webhook", webhookHandler(secret, logger)); err != nil {
			return err
		}
	}
	workers.Go(func() { startLoops(ctx, agent, dcfg, port, cfg.HeartbeatInterval) })
	select {
	case <-ctx.Done():
		return nil
	case err := <-failures:
		return err
	case <-adsDone:
		if ctx.Err() != nil {
			return nil
		}
		return errors.New("ADS stopped unexpectedly")
	}
}

func startLoops(ctx context.Context, agent *connect.Agent, dcfg connect.DiscoveryConfig, port string, retry time.Duration) {
	if agent.IsConfigured() {
		for {
			if err := agent.Register(ctx, port); err == nil {
				break
			}
			log.Println("CP registration failed, retrying")
			select {
			case <-ctx.Done():
				return
			case <-time.After(retry):
			}
		}
		agent.StartHeartbeat(ctx)
	} else {
		log.Println("CP registration skipped (STOA_CONTROL_PLANE_URL or STOA_GATEWAY_API_KEY not set)")
	}
	if dcfg.EnvoyServer == nil {
		agent.StartDiscovery(ctx, dcfg)
	}
	if dcfg.GatewayAdminURL == "" {
		return
	}
	adapter, _, err := connect.ResolveAdapter(ctx, dcfg)
	if err != nil {
		log.Printf("cannot resolve adapter for sync: %v", err)
		return
	}
	if agent.IsConfigured() {
		agent.StartSync(ctx, adapter, dcfg.GatewayAdminURL, connect.SyncConfig{Interval: dcfg.Interval})
		if sse := connect.SSEConfigFromEnv(); sse.Enabled {
			agent.StartDeploymentStream(ctx, adapter, dcfg.GatewayAdminURL, sse)
		} else {
			agent.StartRouteSync(ctx, adapter, dcfg.GatewayAdminURL, connect.RouteSyncConfigFromEnv())
		}
	}
	if vault := connect.VaultConfigFromEnv(); vault.Addr != "" {
		vc, err := connect.NewVaultClientWithContext(ctx, vault)
		if err != nil {
			log.Printf("vault client init failed: %v", err)
			return
		}
		agent.StartCredentialSync(ctx, vc, adapter, dcfg.GatewayAdminURL, connect.CredentialSyncConfigFromEnv())
	}
}
