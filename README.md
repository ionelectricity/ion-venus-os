# iON devices on Venus OS

A driver for Victron's Venus OS that puts the iON Smart Relay and the HANblue meter reader on a GX device's D-Bus, so that the Venus OS GUI and the VRM portal show them: the HANblue as the grid meter, and the relay's channels as AC loads. It runs on the GX device, reads the devices over the local network with the [ion-lan](https://github.com/ionelectricity/ion-lan) Python package, and publishes their readings with Victron's [velib_python](https://github.com/victronenergy/velib_python). It needs neither Node-RED nor MQTT.

<!-- TODO(sampaio96): the full README comes with the driver. -->
