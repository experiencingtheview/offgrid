// Small in-process adapter example. Run it with:
//   RV_HUB_ADAPTER_MODULE=examples/controller-adapter.mjs node server.mjs
//
// Replace `createDemoController()` with your serial, CAN or GPIO controller.
// `read()` returns readings only. Settings and validation stay in the hub.
// `write()` receives the validated action and the hub's next state, so a
// toggle can copy `next` instead of repeating the interlock logic.

export function createDemoController() {
  return {
    battery: {
      soc: 68, solarW: 220, shoreConnected: false, generatorOn: false,
      generatorW: 0, fuelPct: 54, inverterOn: true, tempF: 77,
    },
    water: {
      freshPct: 61, greyPct: 18, blackPct: 9, pumpOn: false, heaterOn: false,
      valves: { fresh: true, city: false, grey: true, black: true }, shutoff: false,
    },
    climate: {
      outsideF: 58,
      zones: { cabin: 69, bedroom: 67, garage: 56 },
    },
    security: { door: "closed", motion: false, storageOpen: false },
    safety: { smoke: false, co: false, propaneLeak: false, waterLeak: false },
    coach: {
      parkingBrake: true, jacks: "retracted", slideOut: "in",
      tires: { frontLeft: 65, frontRight: 65, rearLeft: 65, rearRight: 65 },
    },
    vehicle: {
      engineOn: false, tempF: 118, alternatorW: 0, fuelPct: 70,
      odometerMi: 18420, batteryV: 12.6, hours: 120,
    },
    comms: {
      starlink: { online: true, quality: 4, dataGb: 18.2 },
      cellular: { online: true, quality: 2, dataGb: 4.6 },
      wifi: { online: false, quality: 0, dataGb: 0 },
      radio: { online: true, quality: 3, dataGb: 0 },
    },
    propanePct: 54,
  };
}

function readTelemetry(controller) {
  const { battery, water, climate, security, safety, coach, vehicle, comms } =
    controller;
  return {
    power: {
      batteryPct: battery.soc,
      solarW: battery.solarW,
      shoreConnected: battery.shoreConnected,
      generatorOn: battery.generatorOn,
      generatorW: battery.generatorW,
      fuelPct: battery.fuelPct,
      inverterOn: battery.inverterOn,
      batteryTempF: battery.tempF,
    },
    water: {
      freshPct: water.freshPct,
      greyPct: water.greyPct,
      blackPct: water.blackPct,
      pumpOn: water.pumpOn,
      heaterOn: water.heaterOn,
      valves: { ...water.valves },
      shutoff: water.shutoff,
    },
    climate: {
      outsideF: climate.outsideF,
      zones: {
        cabin: { insideF: climate.zones.cabin },
        bedroom: { insideF: climate.zones.bedroom },
        garage: { insideF: climate.zones.garage },
      },
    },
    security: { ...security },
    safety: { ...safety },
    coach: {
      parkingBrake: coach.parkingBrake,
      jacks: coach.jacks,
      slideOut: coach.slideOut,
      tires: { ...coach.tires },
    },
    vehicle: {
      engineOn: vehicle.engineOn,
      engineTempF: vehicle.tempF,
      alternatorW: vehicle.alternatorW,
      chassisFuelPct: vehicle.fuelPct,
      odometerMi: vehicle.odometerMi,
      batteryV: vehicle.batteryV,
      hours: vehicle.hours,
    },
    // The controller's link names already match the hub's names.
    comms: { links: { ...comms } },
    propanePct: controller.propanePct,
  };
}

// Add the actions your controller supports. The hub has already validated the
// action and calculated `next`; unknown actions are rejected here.
const COMMANDS = {
  toggleShore(controller, _action, next) {
    controller.battery.shoreConnected = next.power.shoreConnected;
    // Shore power stops the generator in the hub's next state.
    controller.battery.generatorOn = next.power.generatorOn;
  },
  togglePump(controller, _action, next) {
    controller.water.pumpOn = next.water.pumpOn;
    // The hub may stop the heater when the pump removes the last supply.
    controller.water.heaterOn = next.water.heaterOn;
  },
  toggleWaterHeater(controller, _action, next) {
    controller.water.heaterOn = next.water.heaterOn;
  },
  setWaterValve(controller, action, next) {
    controller.water.valves[action.valve] = next.water.valves[action.valve];
    // The hub may stop the heater when the last supply closes.
    controller.water.heaterOn = next.water.heaterOn;
  },
  setJacks(controller, _action, next) {
    controller.coach.jacks = next.coach.jacks;
  },
  setSlideOut(controller, _action, next) {
    controller.coach.slideOut = next.coach.slideOut;
  },
};

export function createAdapter(controller = createDemoController()) {
  return {
    name: "example-controller",
    async read() {
      return readTelemetry(controller);
    },
    async write(action, next) {
      const command = COMMANDS[action.type];
      if (!command) {
        throw new Error(`example adapter does not map action: ${action.type}`);
      }
      command(controller, action, next);
    },
  };
}
