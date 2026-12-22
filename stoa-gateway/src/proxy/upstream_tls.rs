//! Additional upstream trust anchors, loaded once per gateway instance.
use reqwest::{Certificate, Client, ClientBuilder};

#[derive(Clone, Debug, Default)]
pub(crate) struct UpstreamTls(Vec<Certificate>);

impl UpstreamTls {
    pub(crate) fn load(path: Option<&str>) -> Result<Self, String> {
        let Some(path) = path else {
            return Ok(Self::default());
        };
        let pem = std::fs::read(path)
            .map_err(|e| format!("Cannot read STOA_UPSTREAM_CA_CERT {path}: {e}"))?;
        let certs = Certificate::from_pem_bundle(&pem)
            .map_err(|e| format!("Invalid PEM in STOA_UPSTREAM_CA_CERT {path}: {e}"))?;
        if certs.is_empty() {
            return Err(format!("No certificates in STOA_UPSTREAM_CA_CERT {path}"));
        }
        let tls = Self(certs);
        // reqwest's rustls backend parses the DER only when building the client.
        tls.builder()
            .build()
            .map_err(|e| format!("Invalid certificate in STOA_UPSTREAM_CA_CERT {path}: {e}"))?;
        Ok(tls)
    }

    pub(crate) fn builder(&self) -> ClientBuilder {
        self.0
            .iter()
            .cloned()
            .fold(Client::builder(), ClientBuilder::add_root_certificate)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use rustls::pki_types::{pem::PemObject, CertificateDer, PrivateKeyDer};
    use std::fs;
    use tokio_rustls::{rustls, TlsAcceptor, TlsConnector};

    const CA: &str = include_str!("../../tests/fixtures/upstream-ca.crt");

    #[test]
    fn regression_upstream_ca_loading() {
        let dir = tempfile::tempdir().unwrap();
        let file = dir.path().join("roots.pem");
        let load = || UpstreamTls::load(file.to_str());
        assert!(load().unwrap_err().contains("STOA_UPSTREAM_CA_CERT"));
        for bad in [
            "",
            "invalid",
            "-----BEGIN CERTIFICATE-----\nAQID\n-----END CERTIFICATE-----\n",
            "-----BEGIN CERTIFICATE-----\n!!\n-----END CERTIFICATE-----\n",
        ] {
            fs::write(&file, bad).unwrap();
            assert!(load().unwrap_err().contains("STOA_UPSTREAM_CA_CERT"));
        }
        for count in [1, 2] {
            fs::write(&file, CA.repeat(count)).unwrap();
            let tls = load().unwrap();
            assert_eq!(tls.0.len(), count);
            tls.builder().build().unwrap();
        }
    }

    #[test]
    fn regression_upstream_ca_is_exclusive_to_backend_clients() {
        let config = crate::config::Config {
            upstream_ca_cert: Some("tests/fixtures/upstream-ca.crt".into()),
            ..Default::default()
        };
        let mut tls = UpstreamTls::load(config.upstream_ca_cert.as_deref()).unwrap();
        assert_eq!(tls.0.len(), 1);
        let clients = crate::state::http_client_builders(&tls);
        clients.http_client.build().unwrap();
        clients.upstream_http_client.build().unwrap();

        // reqwest hides the trust store. Replace the sole fixture root with
        // invalid DER: only builders consuming that root should fail to build.
        tls.0[0] = Certificate::from_der(&[0]).unwrap();
        let clients = crate::state::http_client_builders(&tls);
        clients.http_client.build().unwrap();
        assert!(clients
            .upstream_http_client
            .build()
            .unwrap_err()
            .is_builder());
    }

    #[tokio::test]
    async fn regression_private_ca_requires_matching_san() {
        // Real TLS over a duplex stream. The fixture CN is deliberately wrong.test,
        // and only upstream.test is in the SAN. The leaf uses the test signing key.
        let leaf = include_bytes!("../../tests/fixtures/upstream-leaf.crt");
        let key = crate::auth::jwt::tests::test_signing_pem();
        let server = rustls::ServerConfig::builder()
            .with_no_client_auth()
            .with_single_cert(
                vec![CertificateDer::from_pem_slice(leaf).unwrap()],
                PrivateKeyDer::from_pem_slice(key.as_bytes()).unwrap(),
            )
            .unwrap();
        let acceptor = TlsAcceptor::from(std::sync::Arc::new(server));
        let mut roots = rustls::RootCertStore::empty();
        roots
            .add(CertificateDer::from_pem_slice(CA.as_bytes()).unwrap())
            .unwrap();
        let client = rustls::ClientConfig::builder()
            .with_root_certificates(roots)
            .with_no_client_auth();
        let connector = TlsConnector::from(std::sync::Arc::new(client));
        for host in ["upstream.test", "wrong.test"] {
            let (a, b) = tokio::io::duplex(8192);
            let (result, server) = tokio::join!(
                connector.connect(host.try_into().unwrap(), a),
                acceptor.accept(b)
            );
            if host == "upstream.test" {
                result.unwrap();
                server.unwrap();
            } else {
                assert!(result
                    .unwrap_err()
                    .to_string()
                    .contains("not valid for name"));
            }
        }
    }
}
