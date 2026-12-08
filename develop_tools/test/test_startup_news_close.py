"""Offline close-button regressions; no device, OCR server or game required."""
import os
import ast
import runpy
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import cv2
import numpy as np
from core import image, position
from core.startup_notice import find_global_news_close

ROOT = Path(__file__).resolve().parents[2]
SCREENSHOT = os.environ.get('BAAS_NEWS_SCREENSHOT')


class StartupNewsCloseTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {}, clear=True)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.template = cv2.imread(str(ROOT / 'src/images/Global_zh-tw/main_page/news-close.png'))
        self.assertIsNotNone(self.template)
        self.old_images = position.image_dic
        position.image_dic = {'Global_zh-tw': {'main_page_news-close': self.template}}
        self.addCleanup(setattr, position, 'image_dic', self.old_images)

    def device(self, screenshot, ratio=1):
        return SimpleNamespace(server='Global', identifier='Global_zh-tw', ratio=ratio,
                               latest_img_array=screenshot)

    def frame(self, left=1203, top=27):
        frame = np.full((720,1280,3), 120, dtype=np.uint8)
        h,w = self.template.shape[:2]
        frame[top:top+h,left:left+w] = self.template
        return frame

    def test_all_global_locales_register_the_exact_template(self):
        for locale in ['Global_zh-tw','Global_en-us','Global_ko-kr']:
            data=runpy.run_path(str(ROOT/'src/images'/locale/'x_y_range/main_page.py'))
            self.assertEqual(data['x_y_range']['news-close'],(1203,27,1236,60))
            template=cv2.imread(str(ROOT/'src/images'/locale/'main_page/news-close.png'))
            self.assertTrue(np.array_equal(template,self.template))

    def test_clicks_center_of_x_instead_of_fixed_right_edge(self):
        self.assertEqual(find_global_news_close(self.device(self.frame())), (1219,43))

    def test_finds_button_after_layout_shift(self):
        self.assertEqual(find_global_news_close(self.device(self.frame(1180,40))), (1196,56))

    def test_normalizes_960_and_1920_width_screenshots(self):
        for ratio in [0.75,1.5]:
            screenshot = cv2.resize(self.frame(),None,fx=ratio,fy=ratio,interpolation=cv2.INTER_AREA)
            point=find_global_news_close(self.device(screenshot,ratio))
            self.assertIsNotNone(point)
            self.assertLessEqual(abs(point[0]-1219),1)
            self.assertLessEqual(abs(point[1]-43),1)

    def test_home_icon_and_no_x_are_not_detected(self):
        frame=np.full((720,1280,3),255,dtype=np.uint8)
        home=cv2.imread(str(ROOT/'src/images/Global_zh-tw/main_page/news.png'))
        h,w=home.shape[:2]
        frame[20:20+h,1200:1200+w]=home
        self.assertIsNone(find_global_news_close(self.device(frame)))

    def test_does_not_match_same_x_outside_top_right(self):
        self.assertIsNone(find_global_news_close(self.device(self.frame(500,200))))

    def test_other_servers_are_not_affected(self):
        device=self.device(self.frame())
        device.server='CN'
        self.assertIsNone(find_global_news_close(device))

    @unittest.skipUnless(SCREENSHOT,'User screenshot not supplied')
    def test_real_announcement_screenshot(self):
        screenshot=cv2.imread(SCREENSHOT)
        self.assertEqual(find_global_news_close(self.device(screenshot)),(1219,43))


class NativeNewsPriorityTests(unittest.TestCase):
    def native_loop(self, img_reactions, popups=None):
        tree=ast.parse((ROOT/'core/picture.py').read_text(encoding='utf-8'))
        fn=next(node for node in tree.body if isinstance(node,ast.FunctionDef) and node.name=='co_detect')
        calls=[]
        points=iter([(1219,43),None])
        def locate(baas):
            calls.append('locate')
            return next(points)
        def stage(*args):
            calls.append('stage')
            return True
        namespace={
            'time':__import__('time'), 'find_global_news_close':locate,
            'color':SimpleNamespace(wait_loading=lambda _:None,match_rgb_feature=stage),
            'match_img_feature':lambda *args:False,
            'deal_with_pop_ups':lambda *args:False,
        }
        future=ast.parse('from __future__ import annotations').body[0]
        exec(compile(ast.Module(body=[future,fn],type_ignores=[]),'<native co_detect>','exec'),namespace)
        baas=SimpleNamespace(server='Global',flag_run=True,is_android_device=False,
            screenshot_interval=0.1,update_screenshot_array=lambda:None,
            logger=SimpleNamespace(info=lambda msg:None),
            click=lambda *args,**kwargs:calls.append(('click',args,kwargs)))
        result=namespace['co_detect'](baas,rgb_ends='main_page',img_reactions=img_reactions,
                                      pop_ups_img_reactions=popups)
        return calls,result

    def test_x_is_closed_before_background_home_stage_is_checked(self):
        calls,result=self.native_loop({'main_page_news':(1239,50)})
        self.assertEqual(calls[:2],['locate',('click',(1219,43),{'wait_over':True})])
        self.assertEqual(result,'main_page')
        self.assertEqual(calls.count('stage'),1)

    def test_existing_one_time_news_handlers_get_same_x_priority(self):
        calls,_=self.native_loop({}, {'main_page_news':(1239,50)})
        self.assertEqual(calls[0],'locate')

    def test_unrelated_stages_do_not_get_new_blind_clicks(self):
        calls,result=self.native_loop({})
        self.assertEqual(calls,['stage'])
        self.assertEqual(result,'main_page')


if __name__=='__main__': unittest.main()
