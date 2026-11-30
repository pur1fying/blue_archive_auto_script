from PyQt5.QtCore import QObject

from .expandTemplate import TemplateLayout


class Layout(TemplateLayout):
    def __init__(self, parent=None, config=None):
        TotalForceFightConfig = QObject()
        difficulties = config.static_config.total_assault_difficulties[config.server_mode]
        configItems = [
            {
                'label': TotalForceFightConfig.tr('最高难度'),
                'type': 'combo',
                'key': 'totalForceFightDifficulty',
                'selection': list(difficulties),
            },
            {
                'label': TotalForceFightConfig.tr('首选起始编队（游戏内编队）'),
                'type': 'combo',
                'key': 'totalForceFightFormation',
                'selection': ['1', '2', '3', '4'],
            },
            {
                'label': TotalForceFightConfig.tr('自动进行本战'),
                'type': 'switch',
                'key': 'totalForceFightAutoFight',
            },
            {
                'label': TotalForceFightConfig.tr('本战后自动快速战斗'),
                'type': 'switch',
                'key': 'totalForceFightEnableSweep',
            },
        ]
        super().__init__(parent=parent, configItems=configItems, config=config, context="ConfigTranslation")
        self.config = config
