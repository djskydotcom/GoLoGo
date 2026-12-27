import base64
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import gologo
from PySide6.QtCore import QByteArray, QBuffer, QIODevice, QPoint, QPointF, QRect, QRectF, QSettings, Qt, QTimer
from PySide6.QtGui import QColor, QFontDatabase, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QColorDialog, QComboBox, QFileDialog, QInputDialog, QLabel, QMessageBox, QPushButton


class GoLoGoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.window = gologo.Main()
        self.window.data_dir = self.root
        self.window.settings = QSettings(str(self.root / 'settings.ini'), QSettings.IniFormat)
        self.window.recovery_path = self.root / 'recovery' / 'test.gologo'
        self.window.refresh_recent_projects()
        self.window.show()
        self.app.processEvents()

    def tearDown(self):
        if self.window._psd_import_worker is not None:
            self.window._psd_import_worker.cancel()
            self.window._psd_import_worker.wait(10000)
            self.app.processEvents()
        if self.window._export_worker is not None:
            self.window._export_worker.cancel()
            self.window._export_worker.wait(10000)
            self.app.processEvents()
        self.window._saved_document_signature = self.window._document_signature()
        self.window.close()
        self.window.deleteLater()
        self.app.processEvents()
        self.temp.cleanup()

    def make_image(self):
        image = QImage(12, 8, QImage.Format_ARGB32)
        image.fill(QColor('red'))
        data = QByteArray()
        buffer = QBuffer(data)
        self.assertTrue(buffer.open(QIODevice.WriteOnly))
        self.assertTrue(image.save(buffer, 'PNG'))
        buffer.close()
        raw = base64.b64encode(bytes(data)).decode('ascii')
        model = gologo.Model()
        model.object_type = 'image'
        model.image_data = raw
        model.image_name = 'sample.png'
        model.text = ''
        model.exporting = False
        obj = self.window._create_scene_object(model, 'sample.png', QPointF(20, 10))
        self.window.selected_objects = [obj]
        self.window.set_active_object(obj)
        self.window._apply_selection_visuals()
        self.window._capture_history()
        return raw

    def test_project_assets_roundtrip_and_legacy_images(self):
        raw = self.make_image()
        self.window.copy_object()
        states = self.window._history[-1]['objects']
        self.assertIs(states[-1]['model']['image_data'], states[-2]['model']['image_data'])
        path = self.root / 'project.gologo'
        self.assertTrue(self.window._write_project(str(path)))
        data = json.loads(path.read_text(encoding='utf-8'))
        self.assertEqual(len(data['assets']), 1)
        self.assertEqual(path.read_text(encoding='utf-8').count(raw), 1)
        self.assertTrue(self.window._open_project_path(str(path)))
        self.assertEqual(len(self.window.objects), 3)
        self.assertEqual(self.window.objects[-1].model.image_data, raw)
        self.assertEqual(self.window.objects[-1].item.pixmap.size(), self.window.objects[-2].item.pixmap.size())
        self.assertEqual(self.window.objects[-1].item.pixmap.cacheKey(), self.window.objects[-2].item.pixmap.cacheKey())

        legacy = self.window._state_snapshot()
        self.window._load_project_data(legacy)
        self.assertEqual(self.window.objects[-1].model.image_data, raw)
        self.assertIs(self.window.objects[-1].model.image_data, self.window.objects[-2].model.image_data)

    def test_missing_asset_is_rejected_before_scene_changes(self):
        self.make_image()
        data = self.window.project_data()
        data['assets'].clear()
        with self.assertRaises(ValueError):
            self.window._load_project_data(data)
        self.assertEqual(len(self.window.objects), 2)

    def test_failed_save_keeps_existing_project_and_dirty_state(self):
        path = self.root / 'saved.gologo'
        path.write_text('existing project', encoding='utf-8')
        self.window.text_changed('unsaved')
        with patch.object(gologo.os, 'replace', side_effect=OSError('disk error')), \
             patch.object(QMessageBox, 'critical') as alert:
            self.assertFalse(self.window._write_project(str(path)))
        alert.assert_called_once()
        self.assertEqual(path.read_text(encoding='utf-8'), 'existing project')
        self.assertTrue(self.window._document_is_dirty())
        self.assertEqual(list(self.root.glob('*.tmp')), [])

    def test_delete_undo_redo_and_pending_edit(self):
        self.window.new_object()
        self.window.text_changed('Edited immediately')
        self.window.delete_object()
        self.assertEqual(len(self.window.objects), 1)
        self.window.undo()
        self.assertEqual(len(self.window.objects), 2)
        self.assertEqual(self.window.m.text, 'Edited immediately')
        self.window.redo()
        self.assertEqual(len(self.window.objects), 1)

    def test_copy_paste_and_rename(self):
        self.make_image()
        with patch.object(QInputDialog, 'getText', return_value=('My image', True)):
            self.window.rename_object()
        self.window.copy_to_clipboard()
        self.window.paste_from_clipboard()
        self.assertEqual(self.window.active_object.name, 'My image COPY')
        self.assertFalse(self.window.item.pixmap.isNull())
        self.window.undo()
        self.assertEqual(self.window.active_object.name, 'My image')
        self.window.new_object()
        self.assertIsInstance(self.window.item, gologo.LogoItem)

    def test_group_copy_preserves_offsets_order_and_active_object(self):
        self.window.new_object()
        first, second = self.window.objects
        first.item.setPos(10, 20)
        second.item.setPos(70, 40)
        self.window.selected_objects = [first, second]
        self.window.set_active_object(first)
        self.window._apply_selection_visuals()
        self.window.copy_to_clipboard()
        self.window.paste_from_clipboard()
        self.assertEqual(len(self.window.objects), 4)
        self.assertEqual(self.window.objects[2].item.pos(), QPointF(28, 38))
        self.assertEqual(self.window.objects[3].item.pos(), QPointF(88, 58))
        self.assertIs(self.window.active_object, self.window.objects[2])
        self.assertEqual(self.window.selected_objects, self.window.objects[2:])
        self.window.undo()
        self.assertEqual(len(self.window.objects), 2)

    def test_text_edit_shortcuts_do_not_delete_or_copy_object(self):
        self.window.new_object()
        edit = self.window.text_edit
        edit.setText('abc')
        self.window.object_section.setVisible(True)
        edit.setFocus()
        edit.selectAll()
        QTest.keyClick(edit, Qt.Key_C, Qt.ControlModifier)
        QTest.keyClick(edit, Qt.Key_Delete)
        self.app.processEvents()
        self.assertEqual(len(self.window.objects), 2)
        self.assertEqual(edit.text(), '')
        self.assertEqual(self.app.clipboard().text(), 'abc')

    def test_canvas_shortcuts_and_project_shortcuts(self):
        self.window.new_object()
        view = self.window.view
        view.setFocus()
        QTest.keyClick(view, Qt.Key_C, Qt.ControlModifier)
        QTest.keyClick(view, Qt.Key_V, Qt.ControlModifier)
        self.assertEqual(len(self.window.objects), 3)
        QTest.keyClick(view, Qt.Key_Delete)
        self.assertEqual(len(self.window.objects), 2)
        QTest.keyClick(view, Qt.Key_Z, Qt.ControlModifier)
        self.assertEqual(len(self.window.objects), 3)
        QTest.keyClick(view, Qt.Key_Y, Qt.ControlModifier)
        self.assertEqual(len(self.window.objects), 2)
        path = self.root / 'shortcut.gologo'
        with patch.object(QFileDialog, 'getSaveFileName', return_value=(str(path), '')):
            QTest.keyClick(view, Qt.Key_S, Qt.ControlModifier | Qt.ShiftModifier)
        self.assertTrue(path.exists())
        self.window.text_changed('saved by shortcut')
        QTest.keyClick(view, Qt.Key_S, Qt.ControlModifier)
        self.window.text_changed('changed')
        with patch.object(self.window, '_confirm_discard_or_save', return_value=True), \
             patch.object(QFileDialog, 'getOpenFileName', return_value=(str(path), '')):
            QTest.keyClick(view, Qt.Key_O, Qt.ControlModifier)
        self.assertEqual(self.window.m.text, 'saved by shortcut')

    def test_renamed_text_layer_keeps_name_when_text_changes(self):
        with patch.object(QInputDialog, 'getText', return_value=('Title', True)):
            self.window.rename_object()
        self.window.text_changed('New text')
        self.assertEqual(self.window.active_object.name, 'Title')
        self.assertIn('Title', self.window.object_row_buttons[id(self.window.active_object)].text())

    def test_recent_projects_and_recovery(self):
        self.assertEqual(self.window.autosave_timer.interval(), 300000)
        path = self.root / 'saved.gologo'
        self.assertTrue(self.window._write_project(str(path)))
        self.assertEqual(self.window.recent_projects.itemData(1), str(path))
        self.window.text_changed('temporary')
        with patch.object(self.window, '_confirm_discard_or_save', return_value=True):
            self.window.open_recent_project(1)
        self.assertEqual(self.window.m.text, 'Go!LoGo')
        self.window.text_changed('Recovered text')
        self.assertTrue(self.window.autosave())
        checkpoint = self.window.recovery_path
        self.assertTrue(checkpoint.exists())
        data = json.loads(checkpoint.read_text(encoding='utf-8'))
        self.window._load_project_data(data, str(path), recovered=True)
        self.assertEqual(self.window.m.text, 'Recovered text')
        self.assertTrue(self.window._document_is_dirty())
        self.assertTrue(self.window._write_project(str(path)))
        self.assertFalse(checkpoint.exists())

    def test_startup_recovery_skips_live_session_and_recovers_stale_checkpoint(self):
        self.window.text_changed('Crash recovery')
        self.assertTrue(self.window.autosave())
        checkpoint = self.window.recovery_path
        second = gologo.Main()
        second.data_dir = self.root
        second.settings = QSettings(str(self.root / 'second.ini'), QSettings.IniFormat)
        second.recovery_path = self.root / 'recovery' / 'second.gologo'
        try:
            with patch.object(QMessageBox, 'question', return_value=QMessageBox.Yes) as question:
                second.offer_recovery()
                question.assert_not_called()
                self.window._recovery_lock.unlock()
                self.window._recovery_lock = None
                second.offer_recovery()
                question.assert_called_once()
            self.assertEqual(second.m.text, 'Crash recovery')
            self.assertTrue(second._document_is_dirty())
            self.assertTrue(second.recovery_path.exists())
            self.assertFalse(checkpoint.exists())
        finally:
            second._saved_document_signature = second._document_signature()
            second.close()
            second.deleteLater()
            self.app.processEvents()

    def test_recovery_lock_from_crashed_process_is_reclaimable(self):
        lock_path = self.root / 'crashed.lock'
        code = ("import os,sys; from PySide6.QtCore import QLockFile; "
                "lock=QLockFile(sys.argv[1]); "
                "os._exit(0 if lock.tryLock(0) else 1)")
        subprocess.run([sys.executable, '-c', code, str(lock_path)], check=True, timeout=15)
        lock = gologo.QLockFile(str(lock_path))
        self.assertTrue(lock.tryLock(0))
        lock.unlock()

    def test_alpha_bounds_include_translucent_pixels(self):
        image = QImage(20, 15, QImage.Format_ARGB32)
        image.fill(Qt.transparent)
        image.setPixelColor(2, 4, QColor(0, 0, 0, 1))
        image.setPixelColor(17, 10, QColor(255, 0, 0, 255))
        self.assertEqual(gologo.alpha_bounds(image), (2, 4, 17, 10))

    def test_export_transparency_and_background_encoding(self):
        image, width, height, _ = self.window._render_export_image(1)
        self.assertGreater(width, 0)
        self.assertGreater(height, 0)
        self.assertEqual(image.pixelColor(0, 0).alpha(), 0)
        for kind in ('PNG', 'SVG'):
            path = self.root / ('result.' + kind.lower())
            self.window._start_export(str(path), kind)
            deadline = time.monotonic() + 30
            while self.window._export_pending and time.monotonic() < deadline:
                self.app.processEvents()
                QTest.qWait(10)
            self.assertFalse(self.window._export_pending)
            self.assertTrue(path.exists())
            if kind == 'PNG':
                self.assertFalse(QImage(str(path)).isNull())
            else:
                self.assertIn('data:image/png;base64,', path.read_text(encoding='utf-8'))

    def test_cancelled_export_preserves_existing_file(self):
        image = QImage(10, 10, QImage.Format_ARGB32)
        image.fill(QColor('red'))
        path = self.root / 'existing.png'
        path.write_bytes(b'original')
        worker = gologo.ExportWorker(image, str(path), 'PNG', True, 1)
        results = []
        worker.result.connect(lambda *args: results.append(args))
        worker.cancel()
        worker.run()
        self.assertEqual(results[0][0], 'cancelled')
        self.assertEqual(path.read_bytes(), b'original')

    def test_export_dialog_cancels_worker_without_blocking_editor(self):
        path = self.root / 'existing.png'
        path.write_bytes(b'original')
        entered = threading.Event()
        def wait_for_cancel(image, trim, cancel):
            entered.set()
            if not cancel.wait(10):
                raise TimeoutError('Cancellation was not delivered')
            raise gologo.ExportCancelled()
        with patch.object(gologo, 'prepare_export_image', side_effect=wait_for_cancel):
            self.window._start_export(str(path), 'PNG')
            deadline = time.monotonic() + 10
            while not entered.is_set() and time.monotonic() < deadline:
                self.app.processEvents()
                QTest.qWait(10)
            self.assertTrue(entered.is_set())
            self.window.text_changed('Edited during export')
            button = self.window._export_progress.findChild(QPushButton)
            self.assertIsNotNone(button)
            QTest.mouseClick(button, Qt.LeftButton)
            while self.window._export_pending and time.monotonic() < deadline:
                self.app.processEvents()
                QTest.qWait(10)
            self.assertFalse(self.window._export_pending)
        self.assertEqual(self.window.m.text, 'Edited during export')
        self.assertEqual(path.read_bytes(), b'original')

    def test_extrusion_geometry_cache_reused_and_invalidated(self):
        obj = self.window.active_object
        obj.model.text = 'A'
        obj.model.extrude_depth = 8
        first,_,_,_=self.window._render_export_image(1)
        cached = obj.extrude_item._resolved_cache
        self.assertIsNotNone(cached)
        second,_,_,_=self.window._render_export_image(1)
        self.assertEqual(first, second)
        self.assertIs(obj.extrude_item._resolved_cache, cached)
        obj.model.extrude_depth = 10
        self.window._render_export_image(1)
        self.assertIsNot(obj.extrude_item._resolved_cache, cached)

    def test_edge_geometry_cache_and_hidden_layer(self):
        obj = self.window.active_object
        obj.model.text = 'A'
        obj.model.drips = 1
        edge = obj.edge_overlay
        with patch.object(edge, '_samples', wraps=edge._samples) as samples, \
             patch.object(edge, '_bottom_candidates', wraps=edge._bottom_candidates) as candidates, \
             patch.object(edge, '_choose', wraps=edge._choose) as choose:
            self.window._render_export_image_raw(1)
            self.window._render_export_image_raw(1)
            self.assertEqual(samples.call_count, 1)
            self.assertEqual(candidates.call_count, 1)
            self.assertEqual(choose.call_count, 1)
            obj.model.drip_amount += 1
            self.window._render_export_image_raw(1)
            self.assertEqual(choose.call_count, 2)
            obj.setVisible(False)
            obj.model.text = 'B'
            self.window._render_export_image_raw(1)
            self.assertEqual(samples.call_count, 1)
            obj.setVisible(True)
            self.window._render_export_image_raw(1)
            self.assertEqual(samples.call_count, 2)

    def test_new_effects_render_and_survive_project_roundtrip(self):
        baseline,_,_,_=self.window._render_export_image(1)
        for effect in ('fire','electric','smoke','glass','balloon'):
            setattr(self.window.m,effect,70)
            self.window.refresh()
            image,_,_,_=self.window._render_export_image(1)
            self.assertNotEqual(image,baseline,effect)
            data=self.window.project_data()
            self.window._load_project_data(data)
            self.assertEqual(getattr(self.window.m,effect),70)
            setattr(self.window.m,effect,0)

    def test_shortcut_panel_inventories_controls_and_toggles(self):
        self.assertTrue(self.window.shortcut_panel.isHidden())
        QTest.mouseDClick(self.window.footer_help,Qt.LeftButton)
        self.assertFalse(self.window.shortcut_panel.isHidden())
        labels=' '.join(label.text() for label in self.window.shortcut_panel.findChildren(QLabel))
        for key,description,_ in gologo.SHORTCUT_KEYS:
            self.assertIn(key,labels)
            self.assertIn(description,labels)
        for key,description in gologo.MOUSE_SHORTCUTS:
            self.assertIn(key,labels)
            self.assertIn(description,labels)
        self.window.shortcuts_button.click()
        self.assertTrue(self.window.shortcut_panel.isHidden())

    def test_minimap_click_pans_zoomed_canvas(self):
        self.window.navigator_section.setVisible(True)
        self.window.view.scale(2,2)
        self.window.view.centerOn(0,0)
        self.app.processEvents()
        before=self.window.view.mapToScene(self.window.view.viewport().rect().center())
        target=self.window.minimap.map_rect()
        QTest.mouseClick(self.window.minimap,Qt.LeftButton,pos=QPoint(round(target.right()-3),round(target.center().y())))
        after=self.window.view.mapToScene(self.window.view.viewport().rect().center())
        self.assertGreater(after.x(),before.x()+20)

    def test_font_explorer_cancel_restores_previous_font(self):
        original=self.window.m.family
        def cancel():
            self.window.apply_font('Courier New')
            self.app.activeModalWidget().reject()
        QTimer.singleShot(0,cancel)
        self.window.open_font_explorer()
        self.assertEqual(self.window.m.family,original)
        self.assertFalse(self.window._document_is_dirty())

    def test_font_refresh_updates_inspector_explorer_and_glyph_lab(self):
        original=self.window.m.family
        families=[original]
        observed={}
        with patch.object(QFontDatabase,'families',side_effect=lambda:list(families)):
            families.append('Newly Installed Font')
            self.app.fontDatabaseChanged.emit()
            self.assertGreaterEqual(self.window.font_combo.findText('Newly Installed Font'),0)
            self.assertEqual(self.window.m.family,original)
            families.pop()
            def refresh_explorer():
                dialog=self.app.activeModalWidget()
                try:
                    families.append('Newly Installed Font')
                    next(b for b in dialog.findChildren(QPushButton) if b.text()=='REFRESH FONTS').click()
                    observed['explorer']=[card.family for card in dialog.findChildren(gologo.FontPreview)]
                finally:dialog.reject()
            QTimer.singleShot(0,refresh_explorer)
            self.window.open_font_explorer()
            self.assertIn('Newly Installed Font',observed['explorer'])
            families.pop()
            def refresh_glyphs():
                dialog=self.app.activeModalWidget()
                try:
                    families.append('Newly Installed Font')
                    next(b for b in dialog.findChildren(QPushButton) if b.text()=='REFRESH FONTS').click()
                    observed['glyphs']=dialog.findChild(QComboBox).findText('Newly Installed Font')
                finally:dialog.reject()
            QTimer.singleShot(0,refresh_glyphs)
            self.window.open_glyph_lab()
        self.assertGreaterEqual(observed['glyphs'],0)
        self.assertEqual(self.window.m.family,original)
        self.assertEqual(self.window.font_combo.currentText(),original)

    def test_add_font_file_reports_failure(self):
        with patch.object(QFileDialog,'getOpenFileName',return_value=('bad.ttf','')), \
             patch.object(QFontDatabase,'addApplicationFont',return_value=-1), \
             patch.object(QMessageBox,'critical') as alert:
            self.assertFalse(self.window.add_font_file(self.window))
        alert.assert_called_once()

    def test_preview_crop_fields_and_rendered_dimensions(self):
        image,_=self.window._render_export_image_raw(1)
        dialog=gologo.ExportPreviewDialog(image,QRect(0,0,image.width(),image.height()))
        dialog.fields[0].setValue(100); dialog.fields[1].setValue(120)
        dialog.fields[2].setValue(200); dialog.fields[3].setValue(90)
        self.assertEqual(dialog.preview.crop,QRect(100,120,200,90))
        dialog.preview.start=(10,20); dialog.preview.drag_to(dialog.preview.image_rect().bottomRight())
        self.assertEqual(dialog.preview.crop,QRect(10,20,image.width()-10,image.height()-20))
        self.window.export_crop=QRectF(-100,-50,200,100); self.window.trim_check.setChecked(False)
        output,w,h,_=self.window._render_export_image(1)
        self.assertEqual((w,h),(200,100))
        self.assertFalse(output.isNull())

    def test_jpeg_background_choice(self):
        path=self.root/'chosen.jpg'
        with patch.object(QFileDialog,'getSaveFileName',return_value=(str(path),'')), \
             patch.object(QColorDialog,'getColor',return_value=QColor('#0033ff')) as color, \
             patch.object(QMessageBox,'critical') as alert:
            self.window.export_jpeg()
            deadline=time.monotonic()+30
            while self.window._export_pending and time.monotonic()<deadline:
                self.app.processEvents(); QTest.qWait(10)
        color.assert_called_once()
        self.assertEqual(color.call_args.args[0],QColor('white'))
        alert.assert_not_called()
        image=QImage(str(path))
        self.assertFalse(image.isNull())
        corner=image.pixelColor(0,0)
        self.assertGreater(corner.blue(),230)
        self.assertLess(corner.red(),25)

    def test_crop_dimensions_apply_to_all_flat_exports(self):
        self.window.export_crop=QRectF(-100,-50,200,100)
        self.window.trim_check.setChecked(False)
        self.window.export_scale.setValue(1)
        for kind in ('PNG','JPEG','SVG'):
            with self.subTest(kind=kind):
                path=self.root/('crop.'+kind.lower())
                with patch.object(QMessageBox,'critical') as alert:
                    self.window._start_export(str(path),kind)
                    deadline=time.monotonic()+30
                    while self.window._export_pending and time.monotonic()<deadline:
                        self.app.processEvents(); QTest.qWait(10)
                self.assertFalse(self.window._export_pending)
                alert.assert_not_called()
                if kind=='SVG':
                    match=re.search(r'data:image/png;base64,([^"]+)',path.read_text(encoding='utf-8'))
                    self.assertIsNotNone(match)
                    image=QImage.fromData(base64.b64decode(match.group(1)))
                else:image=QImage(str(path))
                self.assertEqual((image.width(),image.height()),(200,100))

    def test_layered_psd_contains_visible_and_hidden_layers(self):
        from psd_tools import PSDImage
        from PIL import Image
        self.window.text_changed('')
        self.make_image()
        self.window.active_object.name='Visible layer'
        self.window.copy_object()
        hidden=self.window.active_object; hidden.name='Hidden layer'; hidden.setVisible(False)
        before=[obj.item.isVisible() for obj in self.window.objects]
        self.window.export_crop=QRectF(-100,-50,200,100)
        self.window.trim_check.setChecked(False); self.window.export_scale.setValue(1)
        path=self.root/'layers.psd'
        with patch.object(QMessageBox,'critical') as alert:
            self.window._start_export(str(path),'PSD')
            deadline=time.monotonic()+30
            while self.window._export_pending and time.monotonic()<deadline:
                self.app.processEvents(); QTest.qWait(10)
        alert.assert_not_called()
        self.assertTrue(path.exists())
        psd=PSDImage.open(str(path))
        self.assertEqual(psd.size,(200,100))
        self.assertEqual([layer.name for layer in psd],['TEXT','Visible layer','Hidden layer'])
        self.assertEqual([layer.visible for layer in psd],[True,True,False])
        self.assertEqual([obj.item.isVisible() for obj in self.window.objects],before)
        self.assertEqual(psd[1].kind,'pixel')
        self.assertEqual(psd[2].kind,'pixel')
        self.assertEqual(psd.composite().convert('RGBA').getpixel((120,60)),(255,0,0,255))
        self.assertEqual(psd.composite().convert('RGBA').getpixel((138,78))[3],0)
        with Image.open(path) as merged:
            self.assertEqual(merged.size,(200,100))
            self.assertEqual(merged.convert('RGBA').getpixel((120,60)),(255,0,0,255))
            self.assertEqual(merged.convert('RGBA').getpixel((138,78))[3],0)

    def test_psd_hidden_only_trim_and_cancellation(self):
        from psd_tools import PSDImage
        image=QImage(8,6,QImage.Format_ARGB32)
        image.fill(Qt.transparent)
        image.setPixelColor(2,3,QColor('red'))
        layers=[('Hidden',False,image,5,4)]
        output=io.BytesIO()
        self.assertEqual(gologo.write_layered_psd(output,layers,gologo.QSize(20,20),True,threading.Event()),(5,5))
        output.seek(0)
        psd=PSDImage.open(output)
        self.assertEqual(psd.size,(5,5))
        self.assertFalse(psd[0].visible)
        self.assertEqual(psd.topil().convert('RGBA').getpixel((2,2))[3],0)
        cancelled=threading.Event(); cancelled.set()
        with self.assertRaises(gologo.ExportCancelled):
            gologo.write_layered_psd(io.BytesIO(),layers,gologo.QSize(20,20),True,cancelled)

    def test_psd_composite_matches_canvas_with_effects(self):
        from psd_tools import PSDImage
        from PIL import ImageChops
        self.window.m.fire=80
        self.window.m.smoke=60
        self.make_image()
        self.window.export_crop=QRectF(-250,-150,500,300)
        expected,_=self.window._render_export_image_raw(1,self.window.export_crop)
        layers,size,_=self.window._render_psd_layers(1)
        output=io.BytesIO()
        gologo.write_layered_psd(output,layers,size,False,threading.Event())
        output.seek(0)
        actual=PSDImage.open(output).topil().convert('RGBA')
        differences=ImageChops.difference(actual,gologo.qimage_to_pil(expected))
        self.assertTrue(all(maximum<=1 for _,maximum in differences.getextrema()))

    def test_import_psd_layers_order_visibility_position_and_undo(self):
        from PIL import Image
        from psd_tools import PSDImage
        from psd_tools.constants import BlendMode
        psd=PSDImage.new('RGBA',(100,80))
        bottom=psd.create_pixel_layer(Image.new('RGBA',(10,8),'red'),name='Bottom',left=10,top=20,blend_mode=BlendMode.MULTIPLY)
        bottom.create_mask(Image.new('L',(10,8),128),left=10,top=20)
        group=psd.create_group(name='Hidden group',opacity=128); group.visible=False
        group.create_pixel_layer(Image.new('RGBA',(6,8),'blue'),name='Top',left=20,top=10,opacity=128)
        path=self.root/'layered.psd'
        with path.open('wb') as handle:psd.low_level.write(handle)
        self.window.text_changed('Existing work')
        with patch.object(QFileDialog,'getOpenFileName',return_value=(str(path),'')), \
             patch.object(QMessageBox,'warning') as warning, \
             patch.object(QMessageBox,'critical') as error:
            self.window.import_psd()
            deadline=time.monotonic()+30
            while self.window._psd_import_pending and time.monotonic()<deadline:
                self.app.processEvents(); QTest.qWait(10)
        self.assertFalse(self.window._psd_import_pending)
        error.assert_not_called()
        warning.assert_called_once()
        self.assertIn('blend modes',warning.call_args.args[2])
        self.assertIn('Group opacity',warning.call_args.args[2])
        self.assertIn('masks',warning.call_args.args[2])
        self.assertEqual([o.name for o in self.window.objects],['Existing work','Bottom','Hidden group / Top'])
        self.assertEqual([o.visible for o in self.window.objects],[True,True,False])
        self.assertEqual(self.window.objects[1].item.pos(),QPointF(-35,-16))
        self.assertEqual(self.window.objects[2].item.pos(),QPointF(-27,-26))
        self.assertEqual(self.window.objects[2].item.pixmap.toImage().pixelColor(0,0).alpha(),64)
        self.window.undo()
        self.assertEqual(len(self.window.objects),1)
        self.assertEqual(self.window.m.text,'Existing work')
        self.window.redo()
        self.assertEqual([o.name for o in self.window.objects],['Existing work','Bottom','Hidden group / Top'])
        project=self.root/'imported.gologo'
        self.assertTrue(self.window._write_project(str(project)))
        self.assertTrue(self.window._open_project_path(str(project)))
        self.assertFalse(self.window.objects[2].visible)
        self.assertEqual(self.window.objects[2].item.pixmap.toImage().pixelColor(0,0).alpha(),64)

    def test_import_psd_cancel_and_invalid_file_preserve_project(self):
        worker=gologo.PSDImportWorker(str(self.root/'does-not-exist.psd'))
        results=[]; worker.result.connect(lambda *args:results.append(args))
        worker.cancel(); worker.run()
        self.assertEqual(results[0][0],'cancelled')
        path=self.root/'invalid.psd'; path.write_bytes(b'not a PSD')
        with patch.object(QFileDialog,'getOpenFileName',return_value=(str(path),'')), \
             patch.object(QMessageBox,'critical') as error:
            self.window.import_psd()
            deadline=time.monotonic()+30
            while self.window._psd_import_pending and time.monotonic()<deadline:
                self.app.processEvents(); QTest.qWait(10)
        self.assertFalse(self.window._psd_import_pending)
        error.assert_called_once()
        self.assertEqual(len(self.window.objects),1)

    def test_import_psd_progress_cancel_preserves_project(self):
        entered=threading.Event()
        def wait_for_cancel(path,cancel):
            entered.set()
            if not cancel.wait(10):raise TimeoutError('Cancellation was not delivered')
            raise gologo.ExportCancelled()
        with patch.object(QFileDialog,'getOpenFileName',return_value=('test.psd','')), \
             patch.object(gologo,'read_psd_layers',side_effect=wait_for_cancel), \
             patch.object(QMessageBox,'critical') as error:
            self.window.import_psd()
            deadline=time.monotonic()+10
            while not entered.is_set() and time.monotonic()<deadline:
                self.app.processEvents(); QTest.qWait(10)
            self.assertTrue(entered.is_set())
            self.window.text_changed('Edited while importing')
            button=self.window._psd_import_progress.findChild(QPushButton)
            QTest.mouseClick(button,Qt.LeftButton)
            while self.window._psd_import_pending and time.monotonic()<deadline:
                self.app.processEvents(); QTest.qWait(10)
        self.assertFalse(self.window._psd_import_pending)
        error.assert_not_called()
        self.assertEqual(len(self.window.objects),1)
        self.assertEqual(self.window.m.text,'Edited while importing')

    def test_import_flattened_psd_as_single_image(self):
        from PIL import Image
        from psd_tools import PSDImage
        path=self.root/'flat.psd'
        PSDImage.frompil(Image.new('RGBA',(7,5),(100,40,20,128))).save(str(path))
        layers,size,warnings=gologo.read_psd_layers(str(path),threading.Event())
        self.assertEqual(size,(7,5))
        self.assertEqual((layers[0][0],layers[0][1]),('flat',True))
        self.assertIn('no separate layers',warnings[0])
        image=QImage.fromData(base64.b64decode(layers[0][2]))
        self.assertEqual(image.pixelColor(0,0).alpha(),128)

    def test_import_psd_does_not_modify_a_replaced_project(self):
        project=self.window.project_data()
        raw=self.make_image()
        entered=threading.Event(); release=threading.Event()
        def delayed_import(path,cancel):
            entered.set()
            if not release.wait(10):raise TimeoutError('PSD import was not released')
            return [('Foreign layer',True,raw,0,0,12,8)],(12,8),[]
        with patch.object(QFileDialog,'getOpenFileName',return_value=('test.psd','')), \
             patch.object(gologo,'read_psd_layers',side_effect=delayed_import), \
             patch.object(QMessageBox,'warning') as warning, \
             patch.object(QMessageBox,'critical') as error:
            self.window.import_psd()
            deadline=time.monotonic()+10
            while not entered.is_set() and time.monotonic()<deadline:
                self.app.processEvents(); QTest.qWait(10)
            self.assertTrue(entered.is_set())
            self.window._load_project_data(project,'different.gologo')
            release.set()
            while self.window._psd_import_pending and time.monotonic()<deadline:
                self.app.processEvents(); QTest.qWait(10)
        self.assertFalse(self.window._psd_import_pending)
        warning.assert_called_once()
        error.assert_not_called()
        self.assertEqual(len(self.window.objects),1)

    def test_effect_preset_apply_save_reload_delete_and_undo(self):
        self.window.refresh_effect_presets()
        self.window.text_changed('Keep me')
        self.window.m.family='Arial'; self.window.m.fire=50
        self.window.item.setPos(32,45)
        self.window.case_combo.setCurrentText('UPPERCASE')
        index=next((i for i in range(self.window.effect_preset_combo.count()) if self.window.effect_preset_combo.itemData(i)==('starter','NEON GLOW')),-1)
        self.assertGreaterEqual(index,0)
        self.window.effect_preset_combo.setCurrentIndex(index)
        self.window.apply_effect_preset()
        self.assertEqual(self.window.m.fire,0)
        self.assertEqual(self.window.m.glow,10)
        self.assertEqual(self.window.m.text,'KEEP ME')
        self.assertEqual(self.window.case_combo.currentText(),'UPPERCASE')
        self.assertEqual(self.window.item.pos(),QPointF(32,45))
        glow_slider=next(slider for slider,_,attr in self.window.model_bound_sliders if attr=='glow')
        self.assertEqual(glow_slider.value(),10)
        self.window.undo()
        self.assertEqual(self.window.m.fire,50)
        self.window.redo()
        self.window.m.fire=67; self.window.m.edge_seed=9999
        with patch.object(QInputDialog,'getText',return_value=('My look',True)):
            self.window.save_effect_preset()
        self.assertIn('My look',self.window._read_effect_presets())
        self.window.m.fire=0
        self.window.settings.sync()
        self.window.settings=QSettings(str(self.root/'settings.ini'),QSettings.IniFormat)
        self.window.refresh_effect_presets(('saved','My look'))
        self.window.apply_effect_preset()
        self.assertEqual(self.window.m.fire,67)
        self.assertEqual(self.window.m.edge_seed,9999)
        with patch.object(QMessageBox,'question',return_value=QMessageBox.Yes):
            self.window.delete_effect_preset()
        self.assertNotIn('My look',self.window._read_effect_presets())

    def test_corrupt_effect_presets_are_not_overwritten(self):
        self.window.settings.setValue('effect_presets','not json')
        with patch.object(QInputDialog,'getText',return_value=('New look',True)), \
             patch.object(QMessageBox,'warning') as warning:
            self.window.save_effect_preset()
        warning.assert_called_once()
        self.assertEqual(self.window.settings.value('effect_presets'),'not json')

    def test_starter_effect_presets_render_distinct_looks(self):
        original,_,_,_=self.window._render_export_image(1)
        for index in range(len(gologo.STARTER_EFFECT_PRESETS)):
            self.window.effect_preset_combo.setCurrentIndex(index)
            self.window.apply_effect_preset()
            image,_,_,_=self.window._render_export_image(1)
            self.assertNotEqual(image,original,self.window.effect_preset_combo.currentText())


if __name__ == '__main__':
    unittest.main()
