#pragma once

#include <NimBLEDevice.h>
#include <string>

#include "config.h"

namespace moomba {

class BleGateway {
 public:
  void begin(void (*onControlCommand)(const char* cmd)) {
    onCommand_ = onControlCommand;
    NimBLEDevice::init(MOOMBA_BLE_DEVICE_NAME);
    NimBLEDevice::setMTU(MOOMBA_BLE_MTU + 8);
    NimBLEDevice::setPower(ESP_PWR_LVL_P9);

    server_ = NimBLEDevice::createServer();
    server_->setCallbacks(&serverCallbacks_);

    NimBLEService* svc = server_->createService(MOOMBA_BLE_SERVICE_UUID);
    telemetryChar_ = svc->createCharacteristic(
        MOOMBA_BLE_CHAR_TELEMETRY,
        NIMBLE_PROPERTY::READ | NIMBLE_PROPERTY::NOTIFY);
    telemetryChar_->setValue("{\"v\":1,\"ts\":0,\"pgns\":0,\"fps\":0}");

    sniffChar_ = svc->createCharacteristic(
        MOOMBA_BLE_CHAR_PGN_SNIFF,
        NIMBLE_PROPERTY::NOTIFY);

    NimBLECharacteristic* ctrlChar = svc->createCharacteristic(
        MOOMBA_BLE_CHAR_CONTROL,
        NIMBLE_PROPERTY::WRITE | NIMBLE_PROPERTY::WRITE_NR);
    ctrlCallbacks_.owner = this;
    ctrlChar->setCallbacks(&ctrlCallbacks_);

    svc->start();

    NimBLEAdvertising* adv = NimBLEDevice::getAdvertising();
    adv->addServiceUUID(MOOMBA_BLE_SERVICE_UUID);
    adv->setScanResponse(true);
    adv->setMinPreferred(0x06);
    adv->start();
  }

  bool isConnected() const { return serverCallbacks_.connected; }

  void notifyTelemetry(const char* json, size_t len) {
    if (telemetryChar_ == nullptr) return;
    telemetryChar_->setValue(reinterpret_cast<const uint8_t*>(json), len);
    if (serverCallbacks_.connected) {
      telemetryChar_->notify();
    }
  }

  void notifySniff(const char* json, size_t len) {
    if (sniffChar_ == nullptr || !serverCallbacks_.connected) return;
    sniffChar_->setValue(reinterpret_cast<const uint8_t*>(json), len);
    sniffChar_->notify();
  }

 private:
  class ServerCallbacks : public NimBLEServerCallbacks {
   public:
    bool connected = false;
    void onConnect(NimBLEServer*) override { connected = true; }
    void onDisconnect(NimBLEServer*) override {
      connected = false;
      NimBLEDevice::startAdvertising();
    }
  };

  class ControlCallbacks : public NimBLECharacteristicCallbacks {
   public:
    BleGateway* owner = nullptr;
    void onWrite(NimBLECharacteristic* c) override {
      if (owner == nullptr || owner->onCommand_ == nullptr) return;
      std::string val = c->getValue();
      if (!val.empty()) {
        owner->onCommand_(val.c_str());
      }
    }
  };

  NimBLEServer* server_ = nullptr;
  NimBLECharacteristic* telemetryChar_ = nullptr;
  NimBLECharacteristic* sniffChar_ = nullptr;
  ServerCallbacks serverCallbacks_;
  ControlCallbacks ctrlCallbacks_;
  void (*onCommand_)(const char* cmd) = nullptr;
};

}  // namespace moomba
