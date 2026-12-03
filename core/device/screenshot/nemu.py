import os.path
from core.device.nemu_client import NemuClient, NemuIpcIncompatible, NemuIpcError


class NemuScreenshot:
    def __init__(self, conn):
        # C:/Program Files/Netease/MuMu Player 12/shell/MuMuPlayer.exe
        self.config_set = conn.config_set
        self.config = conn.config
        self.logger = conn.logger
        self.serial = conn.serial

        self.nemu_folder = self.config.program_address
        self.nemu_folder = os.path.dirname(self.nemu_folder)
        self.nemu_folder = os.path.dirname(self.nemu_folder)  # C:/Program Files/Netease/MuMu Player 12

        self.instance_id = NemuClient.serial_to_id(self.serial)
        if self.instance_id is not None:
            try:
                self.nemu_client = NemuClient.get_instance(self.nemu_folder, self.instance_id, self.logger)
            except (NemuIpcIncompatible, NemuIpcError) as e:
                self.logger.warning(e.__str__())
                self.logger.info("Emulator info incorrect. Try to auto detect mumu player path.")
                path = NemuClient.get_possible_mumu_folder()
                self.logger.info(f"Auto detect mumu player path: {str(path)}")
                exe_path = NemuClient.get_possible_mumu_exe()
                self.logger.info(f"Auto detect mumu player executable path: {str(exe_path)}")
                if path is not None:
                    self.config_set.set("program_address", exe_path)
                    self.nemu_folder = os.path.dirname(path)
                    try:
                        self.nemu_client = NemuClient.get_instance(self.nemu_folder, self.instance_id, self.logger)
                    except (NemuIpcIncompatible, NemuIpcError) as e:
                        self.logger.error(e.__str__())
                        raise Exception("Unable to init NemuScreenshot with auto detected path.")
                else:
                    self.logger.error("MuMu Player 12 not found.")
                    raise Exception("Unable to use Init NemuScreenshot.")
        else:
            self.logger.error('Can\'t convert serial to instance id.')
            raise Exception("Invalid serial. Unable to use Init NemuScreenshot.")

    def screenshot(self):
        retry_timeouts = (0.5, 1.0, 2.0)
        last_err = None
        for i, timeout in enumerate(retry_timeouts):
            try:
                if i > 0:
                    self.logger.warning(f"Retry : {i} (timeout={timeout}s)")
                return self.nemu_client.screenshot(timeout=timeout)
            except Exception as e:
                last_err = e
                self.logger.warning("Fail to call nemu screenshot.")
                self.logger.warning(repr(e))
                if i + 1 < len(retry_timeouts):
                    try:
                        self.nemu_client.reconnect()
                    except Exception as reconnect_err:
                        self.logger.warning(f"Fail to reconnect nemu client: {repr(reconnect_err)}")
        raise NemuIpcError(f"Fail to call nemu screenshot after {len(retry_timeouts)} attempts: {repr(last_err)}")


