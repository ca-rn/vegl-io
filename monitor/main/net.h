// Rete del monitor: configurazione dal telefono, Wi-Fi, abbinamento e lettura del sinottico.
#pragma once

// avvia il lavoro di rete (un compito sul primo nucleo); NVS, esp_netif ed eventi già pronti
void net_start(const char *firmware_version);

// chiesto dallo schermo: riaprire la configurazione dal telefono
void net_reconfigure(void);
