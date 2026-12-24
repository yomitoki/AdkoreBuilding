"""Tkinter desktop application for building Battle Network loadouts."""

from __future__ import annotations

import json
import os
import uuid
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from tkinter import (
    BOTH,
    END,
    LEFT,
    RIGHT,
    VERTICAL,
    W,
    X,
    Y,
    filedialog,
    messagebox,
    simpledialog,
    ttk,
)
import tkinter as tk
from typing import Dict, List, Optional

from . import __version__
from .effects import annotate_candidate_effects, effect_record_label, patch_card_effects
from .generator import candidate_description, generate_candidates
from .navicust import NaviCustShapeStore, normalize_shape, place_navicust, sample_shape
from .repository import BuildStore, DataRepository, validate_build_payload
from .storage import RecordingStorageSettings
from .validation import folder_total, validate_folder


APP_TITLE = "Adkore Building v{} - ロックマンエグゼ構築サポート".format(__version__)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def new_build() -> dict:
    now = utc_now()
    return {
        "id": str(uuid.uuid4()),
        "name": "新しい構築",
        "version": 1,
        "rule_class": "通常",
        "charge_shot": "",
        "abilities": [],
        "folder": [],
        "selected_candidate": None,
        "notes": "",
        "created_at": now,
        "updated_at": now,
    }


class ShapeEditorDialog:
    def __init__(
        self,
        parent: tk.Tk,
        store: NaviCustShapeStore,
        program: dict,
        on_saved: object,
    ) -> None:
        self.store = store
        self.program = program
        self.on_saved = on_saved
        shape = store.get(program)
        self.normal_cells = {tuple(cell) for cell in shape["normal"]}
        self.compressed_cells = {tuple(cell) for cell in shape["compressed"]}
        self.mode_var = tk.StringVar(value="通常形状")
        self.part_type_var = tk.StringVar(value=shape["part_type"])

        self.window = tk.Toplevel(parent)
        self.window.title("ナビカス形状編集 - {}".format(program.get("name")))
        self.window.transient(parent)
        self.window.resizable(False, False)
        self.window.grab_set()

        outer = ttk.Frame(self.window, padding=12)
        outer.pack(fill=BOTH, expand=True)
        ttk.Label(
            outer,
            text="{} / {}  ※同名・別色のプログラムにも共通適用".format(
                program.get("name"), "サンプル形状" if shape.get("sample") else "編集済み形状"
            ),
            font=("Yu Gothic UI", 11, "bold"),
        ).pack(fill=X, pady=(0, 8))

        settings = ttk.Frame(outer)
        settings.pack(fill=X, pady=(0, 8))
        ttk.Label(settings, text="編集対象").pack(side=LEFT)
        mode = ttk.Combobox(
            settings,
            textvariable=self.mode_var,
            values=["通常形状", "圧縮形状"],
            width=11,
            state="readonly",
        )
        mode.pack(side=LEFT, padx=(4, 14))
        mode.bind("<<ComboboxSelected>>", lambda _event: self._refresh_grid())
        ttk.Label(settings, text="種別").pack(side=LEFT)
        ttk.Combobox(
            settings,
            textvariable=self.part_type_var,
            values=["program", "plus"],
            width=10,
            state="readonly",
        ).pack(side=LEFT, padx=4)

        ttk.Label(
            outer,
            text="マスをクリックして形を変更します。programは中央ライン上、plusはライン外に配置されます。",
            style="Subtle.TLabel",
            wraplength=440,
        ).pack(fill=X, pady=(0, 8))

        grid = ttk.Frame(outer)
        grid.pack()
        self.buttons: Dict[tuple, tk.Button] = {}
        for row in range(5):
            for column in range(5):
                button = tk.Button(
                    grid,
                    width=4,
                    height=2,
                    command=lambda x=column, y=row: self._toggle_cell(x, y),
                )
                button.grid(row=row, column=column, padx=2, pady=2)
                self.buttons[(column, row)] = button

        actions = ttk.Frame(outer)
        actions.pack(fill=X, pady=(10, 0))
        ttk.Button(actions, text="クリア", command=self._clear_current).pack(side=LEFT)
        ttk.Button(actions, text="通常→圧縮へコピー", command=self._copy_to_compressed).pack(side=LEFT, padx=5)
        ttk.Button(actions, text="サンプルへ戻す", command=self._reset_sample).pack(side=LEFT)
        ttk.Button(actions, text="保存", command=self._save).pack(side=RIGHT)
        ttk.Button(actions, text="閉じる", command=self.window.destroy).pack(side=RIGHT, padx=5)
        self._refresh_grid()

    def _current_cells(self) -> set:
        return self.normal_cells if self.mode_var.get() == "通常形状" else self.compressed_cells

    def _toggle_cell(self, x: int, y: int) -> None:
        cells = self._current_cells()
        cell = (x, y)
        if cell in cells:
            cells.remove(cell)
        else:
            cells.add(cell)
        self._refresh_grid()

    def _refresh_grid(self) -> None:
        cells = self._current_cells()
        for cell, button in self.buttons.items():
            selected = cell in cells
            button.configure(
                text="■" if selected else "",
                background="#4F86C6" if selected else "#F2F2F2",
                foreground="#FFFFFF" if selected else "#222222",
                activebackground="#76A5D7",
            )

    def _clear_current(self) -> None:
        self._current_cells().clear()
        self._refresh_grid()

    def _copy_to_compressed(self) -> None:
        self.compressed_cells = set(self.normal_cells)
        self.mode_var.set("圧縮形状")
        self._refresh_grid()

    def _reset_sample(self) -> None:
        shape = sample_shape(self.program)
        self.normal_cells = {tuple(cell) for cell in shape["normal"]}
        self.compressed_cells = {tuple(cell) for cell in shape["compressed"]}
        self.part_type_var.set(shape["part_type"])
        self._refresh_grid()

    def _save(self) -> None:
        try:
            normal = normalize_shape(self.normal_cells)
            compressed = normalize_shape(self.compressed_cells)
            self.store.save(
                self.program,
                normal=normal,
                compressed=compressed,
                part_type=self.part_type_var.get(),
            )
        except ValueError as error:
            messagebox.showwarning("形状", str(error), parent=self.window)
            return
        if callable(self.on_saved):
            self.on_saved()
        self.window.destroy()


class AdkoreApp:
    def __init__(
        self,
        root: tk.Tk,
        repository: Optional[DataRepository] = None,
        build_store: Optional[BuildStore] = None,
    ) -> None:
        self.root = root
        self.repository = repository or DataRepository()
        self.build_store = build_store or BuildStore(self.repository.user_dir)
        self.shape_store = NaviCustShapeStore(self.repository.user_dir)
        self.recording_storage = RecordingStorageSettings(self.repository.user_dir)
        self.build = new_build()
        self.folder: Dict[str, dict] = {}
        self.selected_abilities: List[str] = []
        self.candidates: List[dict] = []
        self.selected_candidate: Optional[dict] = None
        self._changing_version = False

        self.version_var = tk.StringVar(value="EXE1")
        self.rule_var = tk.StringVar(value="通常")
        self.name_var = tk.StringVar(value=self.build["name"])
        self.charge_shot_var = tk.StringVar(value="")
        self.status_var = tk.StringVar(value="準備完了")
        self.folder_status_var = tk.StringVar(value="0/30枚")
        self.chip_search_var = tk.StringVar(value="")
        self.code_filter_var = tk.StringVar(value="すべて")
        self.program_search_var = tk.StringVar(value="")
        self.patch_search_var = tk.StringVar(value="")
        self.ability_search_var = tk.StringVar(value="")
        self.exe6_overhang_var = tk.BooleanVar(value=True)
        self.recording_root_var = tk.StringVar(
            value=str(self.recording_storage.root) if self.recording_storage.root else ""
        )
        self.recording_storage_status_var = tk.StringVar(
            value=self.recording_storage.status_text()
        )

        self._configure_window()
        self._build_ui()
        self._bind_traces()
        self._refresh_for_version()
        self._refresh_saved_builds()
        self._refresh_custom_chips()

    @property
    def version(self) -> int:
        return int(self.version_var.get().replace("EXE", ""))

    def _configure_window(self) -> None:
        self.root.title(APP_TITLE)
        self.root.geometry("1240x840")
        self.root.minsize(1040, 700)
        style = ttk.Style(self.root)
        if "vista" in style.theme_names():
            style.theme_use("vista")
        style.configure("TLabel", font=("Yu Gothic UI", 10))
        style.configure("TButton", font=("Yu Gothic UI", 10), padding=(8, 4))
        style.configure("TEntry", font=("Yu Gothic UI", 10))
        style.configure("Treeview", font=("Yu Gothic UI", 10), rowheight=25)
        style.configure("Treeview.Heading", font=("Yu Gothic UI", 10, "bold"))
        style.configure("Header.TLabel", font=("Yu Gothic UI", 16, "bold"))
        style.configure("Subtle.TLabel", foreground="#555555")
        style.configure("Danger.TLabel", foreground="#A61B1B")

    def _build_ui(self) -> None:
        outer = ttk.Frame(self.root, padding=12)
        outer.pack(fill=BOTH, expand=True)

        header = ttk.Frame(outer)
        header.pack(fill=X, pady=(0, 10))
        ttk.Label(header, text="Adkore Building", style="Header.TLabel").pack(side=LEFT)
        ttk.Label(header, text="  ロックマンエグゼ1～6 構築サポート", style="Subtle.TLabel").pack(side=LEFT)

        controls = ttk.Frame(outer)
        controls.pack(fill=X, pady=(0, 10))
        ttk.Label(controls, text="作品").pack(side=LEFT)
        self.version_combo = ttk.Combobox(
            controls,
            textvariable=self.version_var,
            values=["EXE{}".format(index) for index in range(1, 7)],
            width=7,
            state="readonly",
        )
        self.version_combo.pack(side=LEFT, padx=(5, 16))
        self.version_combo.bind("<<ComboboxSelected>>", self._on_version_changed)

        ttk.Label(controls, text="ルール").pack(side=LEFT)
        self.rule_combo = ttk.Combobox(controls, textvariable=self.rule_var, width=11, state="readonly")
        self.rule_combo.pack(side=LEFT, padx=(5, 16))
        self.rule_combo.bind("<<ComboboxSelected>>", lambda _event: self._refresh_customization_sources())

        ttk.Label(controls, text="構築名").pack(side=LEFT)
        ttk.Entry(controls, textvariable=self.name_var, width=28).pack(side=LEFT, padx=(5, 16), fill=X, expand=True)

        ttk.Label(controls, text="CS").pack(side=LEFT)
        self.cs_combo = ttk.Combobox(controls, textvariable=self.charge_shot_var, width=24)
        self.cs_combo.pack(side=LEFT, padx=(5, 0))

        toolbar = ttk.Frame(outer)
        toolbar.pack(fill=X, pady=(0, 8))
        ttk.Button(toolbar, text="新規", command=self._new_build).pack(side=LEFT)
        ttk.Button(toolbar, text="保存", command=self._save_build).pack(side=LEFT, padx=5)
        ttk.Button(toolbar, text="名前を付けて保存", command=self._save_as).pack(side=LEFT)
        ttk.Button(toolbar, text="現在の構築を削除", command=self._delete_current_build).pack(side=LEFT, padx=5)
        ttk.Button(toolbar, text="JSON書き出し", command=self._export_build).pack(side=RIGHT)
        ttk.Button(toolbar, text="JSON読込", command=self._import_build).pack(side=RIGHT, padx=5)

        self.notebook = ttk.Notebook(outer)
        self.notebook.pack(fill=BOTH, expand=True)
        self._build_folder_tab()
        self._build_program_tab()
        self._build_patch_card_tab()
        self._build_customization_tab()
        self._build_saved_tab()
        self._build_data_tab()

        footer = ttk.Frame(outer)
        footer.pack(fill=X, pady=(8, 0))
        ttk.Label(footer, textvariable=self.status_var, style="Subtle.TLabel").pack(side=LEFT)

    def _build_folder_tab(self) -> None:
        tab = ttk.Frame(self.notebook, padding=10)
        self.notebook.add(tab, text="チップフォルダ")
        pane = ttk.Panedwindow(tab, orient=tk.HORIZONTAL)
        pane.pack(fill=BOTH, expand=True)

        catalog_frame = ttk.Labelframe(pane, text="チップデータ", padding=8)
        folder_frame = ttk.Labelframe(pane, text="現在のフォルダ", padding=8)
        pane.add(catalog_frame, weight=3)
        pane.add(folder_frame, weight=2)

        filters = ttk.Frame(catalog_frame)
        filters.pack(fill=X, pady=(0, 7))
        ttk.Label(filters, text="検索").pack(side=LEFT)
        ttk.Entry(filters, textvariable=self.chip_search_var).pack(side=LEFT, padx=5, fill=X, expand=True)
        ttk.Label(filters, text="コード").pack(side=LEFT, padx=(8, 0))
        self.code_combo = ttk.Combobox(filters, textvariable=self.code_filter_var, width=7, state="readonly")
        self.code_combo.pack(side=LEFT, padx=5)
        self.code_combo.bind("<<ComboboxSelected>>", lambda _event: self._refresh_chip_catalog())

        catalog_table = ttk.Frame(catalog_frame)
        catalog_table.pack(fill=BOTH, expand=True)
        self.chip_tree = ttk.Treeview(catalog_table, columns=("name", "code", "source"), show="headings")
        self.chip_tree.heading("name", text="チップ名")
        self.chip_tree.heading("code", text="コード")
        self.chip_tree.heading("source", text="データ")
        self.chip_tree.column("name", width=230, anchor=W)
        self.chip_tree.column("code", width=65, anchor=tk.CENTER)
        self.chip_tree.column("source", width=145, anchor=W)
        chip_scroll = ttk.Scrollbar(catalog_table, orient=VERTICAL, command=self.chip_tree.yview)
        self.chip_tree.configure(yscrollcommand=chip_scroll.set)
        self.chip_tree.pack(side=LEFT, fill=BOTH, expand=True)
        chip_scroll.pack(side=RIGHT, fill=Y)
        self.chip_tree.bind("<Double-1>", lambda _event: self._add_selected_chip())

        chip_actions = ttk.Frame(catalog_frame)
        chip_actions.pack(fill=X, pady=(8, 0))
        ttk.Label(chip_actions, text="枚数").pack(side=LEFT)
        self.add_quantity_var = tk.IntVar(value=1)
        tk.Spinbox(chip_actions, from_=1, to=30, width=4, textvariable=self.add_quantity_var).pack(side=LEFT, padx=5)
        ttk.Button(chip_actions, text="フォルダへ追加", command=self._add_selected_chip).pack(side=LEFT)

        folder_top = ttk.Frame(folder_frame)
        folder_top.pack(fill=X, pady=(0, 7))
        ttk.Label(folder_top, textvariable=self.folder_status_var, font=("Yu Gothic UI", 11, "bold")).pack(side=LEFT)
        ttk.Button(folder_top, text="すべて消去", command=self._clear_folder).pack(side=RIGHT)

        folder_table = ttk.Frame(folder_frame)
        folder_table.pack(fill=BOTH, expand=True)
        self.folder_tree = ttk.Treeview(folder_table, columns=("name", "code", "quantity"), show="headings")
        self.folder_tree.heading("name", text="チップ名")
        self.folder_tree.heading("code", text="コード")
        self.folder_tree.heading("quantity", text="枚数")
        self.folder_tree.column("name", width=220, anchor=W)
        self.folder_tree.column("code", width=65, anchor=tk.CENTER)
        self.folder_tree.column("quantity", width=55, anchor=tk.CENTER)
        folder_scroll = ttk.Scrollbar(folder_table, orient=VERTICAL, command=self.folder_tree.yview)
        self.folder_tree.configure(yscrollcommand=folder_scroll.set)
        self.folder_tree.pack(side=LEFT, fill=BOTH, expand=True)
        folder_scroll.pack(side=RIGHT, fill=Y)

        actions = ttk.Frame(folder_frame)
        actions.pack(fill=X, pady=(8, 0))
        ttk.Button(actions, text="+1", command=lambda: self._change_folder_quantity(1)).pack(side=LEFT)
        ttk.Button(actions, text="-1", command=lambda: self._change_folder_quantity(-1)).pack(side=LEFT, padx=5)
        ttk.Button(actions, text="選択を削除", command=self._remove_folder_item).pack(side=LEFT)
        self.folder_validation_label = ttk.Label(folder_frame, text="", wraplength=430, justify=LEFT)
        self.folder_validation_label.pack(fill=X, pady=(8, 0))

    def _build_program_tab(self) -> None:
        tab = ttk.Frame(self.notebook, padding=10)
        self.notebook.add(tab, text="ナビカス")

        top = ttk.Frame(tab)
        top.pack(fill=X, pady=(0, 8))
        ttk.Label(top, text="Excelのプログラムトレード行順で表示します。").pack(side=LEFT)
        ttk.Label(top, text="検索").pack(side=LEFT, padx=(24, 4))
        ttk.Entry(top, textvariable=self.program_search_var, width=30).pack(side=LEFT)
        ttk.Button(top, text="選択を希望アビリティへ追加", command=self._add_selected_programs).pack(side=RIGHT)
        ttk.Button(top, text="選択形状を編集", command=self._edit_selected_program_shape).pack(side=RIGHT, padx=5)

        pane = ttk.Panedwindow(tab, orient=tk.HORIZONTAL)
        pane.pack(fill=BOTH, expand=True)
        table = ttk.Frame(pane)
        board_frame = ttk.Labelframe(pane, text="5×5 ナビカス盤面", padding=7)
        pane.add(table, weight=3)
        pane.add(board_frame, weight=2)

        program_table_body = ttk.Frame(table)
        program_table_body.pack(fill=BOTH, expand=True)
        self.program_tree = ttk.Treeview(
            program_table_body,
            columns=("number", "name", "color", "compression", "shape"),
            show="headings",
        )
        for key, label, width in [
            ("number", "No", 55),
            ("name", "プログラム名", 235),
            ("color", "色", 48),
            ("compression", "圧縮", 72),
            ("shape", "形状", 140),
        ]:
            self.program_tree.heading(key, text=label)
            self.program_tree.column(key, width=width, anchor=W)
        scroll = ttk.Scrollbar(program_table_body, orient=VERTICAL, command=self.program_tree.yview)
        self.program_tree.configure(yscrollcommand=scroll.set)
        self.program_tree.pack(side=LEFT, fill=BOTH, expand=True)
        scroll.pack(side=RIGHT, fill=Y)
        self.program_tree.bind("<Double-1>", lambda _event: self._add_selected_programs())
        self.program_status_var = tk.StringVar()
        ttk.Label(table, textvariable=self.program_status_var, style="Subtle.TLabel").pack(fill=X, pady=(8, 0))

        board_controls = ttk.Frame(board_frame)
        board_controls.pack(fill=X, pady=(0, 6))
        self.overhang_check = ttk.Checkbutton(
            board_controls,
            text="EXE6 はみ出しを許可",
            variable=self.exe6_overhang_var,
            command=self._replace_selected_candidate,
        )
        self.overhang_check.pack(side=LEFT)
        ttk.Button(board_controls, text="自動配置", command=self._replace_selected_candidate).pack(side=RIGHT)
        ttk.Button(board_controls, text="クリア", command=self._clear_navicust_board).pack(side=RIGHT, padx=5)

        self.navicust_canvas = tk.Canvas(
            board_frame,
            width=390,
            height=330,
            background="#FAFAFA",
            highlightthickness=1,
            highlightbackground="#B0B0B0",
        )
        self.navicust_canvas.pack(fill=BOTH, expand=True)
        self.layout_status_var = tk.StringVar(value="候補を採用すると自動配置します。")
        ttk.Label(
            board_frame,
            textvariable=self.layout_status_var,
            style="Subtle.TLabel",
            wraplength=410,
        ).pack(fill=X, pady=(6, 2))
        self.layout_detail = tk.Text(
            board_frame, wrap=tk.WORD, font=("Yu Gothic UI", 9), width=42, height=4
        )
        self.layout_detail.pack(fill=X)

    def _build_patch_card_tab(self) -> None:
        tab = ttk.Frame(self.notebook, padding=10)
        self.notebook.add(tab, text="改造カード")

        top = ttk.Frame(tab)
        top.pack(fill=X, pady=(0, 8))
        self.patch_status_var = tk.StringVar()
        ttk.Label(top, textvariable=self.patch_status_var).pack(side=LEFT)
        ttk.Label(top, text="検索").pack(side=LEFT, padx=(24, 4))
        ttk.Entry(top, textvariable=self.patch_search_var, width=28).pack(side=LEFT)
        ttk.Button(top, text="選択カードのCSを設定", command=self._set_cs_from_selected_card).pack(side=RIGHT)

        pane = ttk.Panedwindow(tab, orient=tk.HORIZONTAL)
        pane.pack(fill=BOTH, expand=True)
        table_frame = ttk.Frame(pane)
        detail_frame = ttk.Labelframe(pane, text="カード詳細", padding=6)
        pane.add(table_frame, weight=3)
        pane.add(detail_frame, weight=2)

        self.patch_tree = ttk.Treeview(
            table_frame,
            columns=("id", "name", "limit", "cs", "status"),
            show="headings",
        )
        for key, label, width in [
            ("id", "ID", 110),
            ("name", "カード名", 250),
            ("limit", "容量／アドレス", 105),
            ("cs", "CS", 170),
            ("status", "扱い", 80),
        ]:
            self.patch_tree.heading(key, text=label)
            self.patch_tree.column(key, width=width, anchor=W)
        scroll = ttk.Scrollbar(table_frame, orient=VERTICAL, command=self.patch_tree.yview)
        self.patch_tree.configure(yscrollcommand=scroll.set)
        self.patch_tree.pack(side=LEFT, fill=BOTH, expand=True)
        scroll.pack(side=RIGHT, fill=Y)
        self.patch_tree.bind("<<TreeviewSelect>>", self._show_patch_card_detail)

        self.patch_detail = tk.Text(
            detail_frame, wrap=tk.WORD, font=("Yu Gothic UI", 10), width=42, height=18
        )
        self.patch_detail.pack(fill=BOTH, expand=True)

    def _build_customization_tab(self) -> None:
        tab = ttk.Frame(self.notebook, padding=10)
        self.notebook.add(tab, text="候補生成")
        self.candidate_tab = tab

        selectors = ttk.Frame(tab)
        selectors.pack(fill=X, pady=(0, 8))
        ttk.Label(selectors, text="欲しいアビリティ").pack(side=LEFT)
        ttk.Entry(selectors, textvariable=self.ability_search_var, width=30).pack(side=LEFT, padx=6)
        ttk.Button(selectors, text="候補を生成", command=self._generate_candidates).pack(side=RIGHT)
        self.maximum_var = tk.IntVar(value=80)
        tk.Spinbox(selectors, from_=10, to=200, increment=10, width=5, textvariable=self.maximum_var).pack(side=RIGHT, padx=5)
        ttk.Label(selectors, text="最大件数").pack(side=RIGHT)

        selection_pane = ttk.Panedwindow(tab, orient=tk.HORIZONTAL)
        selection_pane.pack(fill=X, pady=(0, 8))
        available_frame = ttk.Labelframe(selection_pane, text="候補アビリティ", padding=6)
        chosen_frame = ttk.Labelframe(selection_pane, text="選択済み", padding=6)
        selection_pane.add(available_frame, weight=3)
        selection_pane.add(chosen_frame, weight=2)

        self.available_ability_list = tk.Listbox(available_frame, height=8, selectmode=tk.EXTENDED, font=("Yu Gothic UI", 10))
        self.available_ability_list.pack(side=LEFT, fill=BOTH, expand=True)
        available_scroll = ttk.Scrollbar(available_frame, orient=VERTICAL, command=self.available_ability_list.yview)
        self.available_ability_list.configure(yscrollcommand=available_scroll.set)
        available_scroll.pack(side=RIGHT, fill=Y)
        self.available_ability_list.bind("<Double-1>", lambda _event: self._add_abilities())
        ttk.Button(available_frame, text="選択を追加 →", command=self._add_abilities).pack(side=RIGHT, padx=6)

        self.selected_ability_list = tk.Listbox(chosen_frame, height=8, selectmode=tk.EXTENDED, font=("Yu Gothic UI", 10))
        self.selected_ability_list.pack(side=LEFT, fill=BOTH, expand=True)
        chosen_scroll = ttk.Scrollbar(chosen_frame, orient=VERTICAL, command=self.selected_ability_list.yview)
        self.selected_ability_list.configure(yscrollcommand=chosen_scroll.set)
        chosen_scroll.pack(side=RIGHT, fill=Y)
        ttk.Button(chosen_frame, text="← 選択を外す", command=self._remove_abilities).pack(side=RIGHT, padx=6)

        result_pane = ttk.Panedwindow(tab, orient=tk.HORIZONTAL)
        result_pane.pack(fill=BOTH, expand=True)
        result_frame = ttk.Labelframe(result_pane, text="組合せ候補", padding=6)
        detail_frame = ttk.Labelframe(result_pane, text="候補詳細", padding=6)
        result_pane.add(result_frame, weight=3)
        result_pane.add(detail_frame, weight=2)

        self.candidate_tree = ttk.Treeview(
            result_frame,
            columns=("status", "navicust", "cards", "compression", "missing"),
            show="headings",
        )
        for key, label, width in [
            ("status", "判定", 75),
            ("navicust", "ナビカス", 240),
            ("cards", "改造カード", 220),
            ("compression", "圧縮", 75),
            ("missing", "不足", 150),
        ]:
            self.candidate_tree.heading(key, text=label)
            self.candidate_tree.column(key, width=width, anchor=W)
        result_scroll = ttk.Scrollbar(result_frame, orient=VERTICAL, command=self.candidate_tree.yview)
        self.candidate_tree.configure(yscrollcommand=result_scroll.set)
        self.candidate_tree.pack(side=LEFT, fill=BOTH, expand=True)
        result_scroll.pack(side=RIGHT, fill=Y)
        self.candidate_tree.bind("<<TreeviewSelect>>", self._show_candidate_detail)
        self.candidate_tree.bind("<Double-1>", lambda _event: self._adopt_candidate())

        self.candidate_detail = tk.Text(
            detail_frame, wrap=tk.WORD, font=("Yu Gothic UI", 10), width=42, height=12
        )
        self.candidate_detail.pack(fill=BOTH, expand=True)
        ttk.Button(detail_frame, text="この候補を構築へ採用", command=self._adopt_candidate).pack(fill=X, pady=(6, 0))

    def _build_saved_tab(self) -> None:
        tab = ttk.Frame(self.notebook, padding=10)
        self.notebook.add(tab, text="保存済み構築")
        saved_table = ttk.Frame(tab)
        saved_table.pack(fill=BOTH, expand=True)
        self.saved_tree = ttk.Treeview(saved_table, columns=("name", "version", "rule", "updated"), show="headings")
        for key, label, width in [
            ("name", "構築名", 360),
            ("version", "作品", 80),
            ("rule", "ルール", 100),
            ("updated", "更新日時", 220),
        ]:
            self.saved_tree.heading(key, text=label)
            self.saved_tree.column(key, width=width, anchor=W)
        saved_scroll = ttk.Scrollbar(saved_table, orient=VERTICAL, command=self.saved_tree.yview)
        self.saved_tree.configure(yscrollcommand=saved_scroll.set)
        self.saved_tree.pack(side=LEFT, fill=BOTH, expand=True)
        saved_scroll.pack(side=RIGHT, fill=Y)
        self.saved_tree.bind("<Double-1>", lambda _event: self._load_selected_saved())
        actions = ttk.Frame(tab)
        actions.pack(fill=X, pady=(8, 0))
        ttk.Button(actions, text="読込", command=self._load_selected_saved).pack(side=LEFT)
        ttk.Button(actions, text="削除", command=self._delete_selected_saved).pack(side=LEFT, padx=5)
        ttk.Button(actions, text="一覧更新", command=self._refresh_saved_builds).pack(side=LEFT)
        notes_frame = ttk.Labelframe(tab, text="構築メモ", padding=6)
        notes_frame.pack(fill=X, pady=(8, 0))
        self.notes_text = tk.Text(notes_frame, wrap=tk.WORD, height=5, font=("Yu Gothic UI", 10))
        self.notes_text.pack(fill=X)

    def _build_data_tab(self) -> None:
        tab = ttk.Frame(self.notebook, padding=10)
        self.notebook.add(tab, text="データ管理")
        top = ttk.Frame(tab)
        top.pack(fill=X)
        ttk.Label(
            top,
            text="トレード表にない交換不可チップは、ここから追加できます。追加分はユーザーデータへ保存されます。",
            wraplength=900,
        ).pack(side=LEFT, fill=X, expand=True)
        ttk.Button(top, text="custom_data.jsonを開く", command=self._open_custom_data).pack(side=RIGHT)
        ttk.Button(top, text="データ再読込", command=self._reload_data).pack(side=RIGHT, padx=5)

        recording_frame = ttk.Labelframe(tab, text="録画・大容量データの保存先", padding=8)
        recording_frame.pack(fill=X, pady=(10, 0))
        ttk.Label(
            recording_frame,
            text="録画本体はCドライブ固定にせず、指定した共通ルート内の種別別フォルダへ保存します。",
            wraplength=1060,
        ).pack(fill=X, pady=(0, 6))
        recording_row = ttk.Frame(recording_frame)
        recording_row.pack(fill=X)
        ttk.Label(recording_row, text="共通ルート").pack(side=LEFT)
        ttk.Entry(recording_row, textvariable=self.recording_root_var).pack(
            side=LEFT, fill=X, expand=True, padx=6
        )
        ttk.Button(recording_row, text="参照…", command=self._choose_recording_storage_root).pack(side=LEFT)
        ttk.Button(recording_row, text="設定を保存", command=self._save_recording_storage_root).pack(side=LEFT, padx=5)
        ttk.Button(
            recording_row,
            text="コマンド録画先を開く",
            command=self._open_command_recording_directory,
        ).pack(side=LEFT)
        ttk.Label(
            recording_frame,
            textvariable=self.recording_storage_status_var,
            style="Subtle.TLabel",
            wraplength=1080,
        ).pack(fill=X, pady=(6, 0))

        form = ttk.Labelframe(tab, text="カスタムチップ追加", padding=8)
        form.pack(fill=X, pady=10)
        self.custom_version_var = tk.StringVar(value="EXE1")
        self.custom_name_var = tk.StringVar()
        self.custom_code_var = tk.StringVar()
        self.custom_class_var = tk.StringVar()
        self.custom_mb_var = tk.StringVar()
        for label, widget in [
            ("作品", ttk.Combobox(form, textvariable=self.custom_version_var, values=["EXE{}".format(i) for i in range(1, 7)], width=7, state="readonly")),
            ("チップ名", ttk.Entry(form, textvariable=self.custom_name_var, width=24)),
            ("コード", ttk.Entry(form, textvariable=self.custom_code_var, width=6)),
            ("クラス", ttk.Combobox(form, textvariable=self.custom_class_var, values=["", "standard", "mega", "giga"], width=10)),
            ("MB", ttk.Entry(form, textvariable=self.custom_mb_var, width=7)),
        ]:
            ttk.Label(form, text=label).pack(side=LEFT, padx=(6, 3))
            widget.pack(side=LEFT)
        ttk.Button(form, text="追加", command=self._add_custom_chip).pack(side=LEFT, padx=10)

        self.custom_chip_tree = ttk.Treeview(tab, columns=("version", "name", "code", "class", "mb"), show="headings")
        for key, label, width in [
            ("version", "作品", 70),
            ("name", "チップ名", 280),
            ("code", "コード", 70),
            ("class", "クラス", 100),
            ("mb", "MB", 70),
        ]:
            self.custom_chip_tree.heading(key, text=label)
            self.custom_chip_tree.column(key, width=width, anchor=W)
        self.custom_chip_tree.pack(fill=BOTH, expand=True)
        data_bottom = ttk.Frame(tab)
        data_bottom.pack(fill=X, pady=(8, 0))
        ttk.Button(data_bottom, text="選択した追加チップを削除", command=self._delete_custom_chip).pack(side=LEFT)
        self.data_summary_var = tk.StringVar()
        ttk.Label(data_bottom, textvariable=self.data_summary_var, style="Subtle.TLabel").pack(side=RIGHT)

    def _bind_traces(self) -> None:
        self.chip_search_var.trace_add("write", lambda *_args: self._refresh_chip_catalog())
        self.program_search_var.trace_add("write", lambda *_args: self._refresh_program_catalog())
        self.patch_search_var.trace_add("write", lambda *_args: self._refresh_patch_card_catalog())
        self.ability_search_var.trace_add("write", lambda *_args: self._refresh_ability_list())

    def _on_version_changed(self, _event: object = None) -> None:
        if self._changing_version:
            return
        if self.folder and not messagebox.askyesno("作品変更", "作品を変更すると現在のフォルダを空にします。続行しますか？"):
            self._changing_version = True
            self.version_var.set("EXE{}".format(self.build.get("version", 1)))
            self._changing_version = False
            return
        self.folder.clear()
        self.selected_abilities = []
        self.candidates = []
        self.selected_candidate = None
        self._refresh_for_version()

    def _refresh_for_version(self) -> None:
        if self.version >= 4:
            self.rule_combo.configure(values=["シニア", "マスターズ"])
            if self.rule_var.get() not in ("シニア", "マスターズ"):
                self.rule_var.set("シニア")
        else:
            self.rule_combo.configure(values=["通常"])
            self.rule_var.set("通常")
        self._refresh_chip_filters()
        self._refresh_chip_catalog()
        self._refresh_folder()
        self._refresh_program_catalog()
        self._refresh_patch_card_catalog()
        self._refresh_customization_sources()
        if self.version == 6:
            self.overhang_check.configure(state="normal")
        else:
            self.overhang_check.configure(state="disabled")
        if self.selected_candidate:
            annotate_candidate_effects(self.selected_candidate)
        layout = (self.selected_candidate or {}).get("navicust_layout")
        summary = (self.selected_candidate or {}).get("effect_summary")
        self._draw_navicust_board(layout, summary)
        self.custom_version_var.set("EXE{}".format(self.version))
        if self.version < 3:
            self.status_var.set("EXE1・2にはナビカスタマイザーがないため、フォルダ構築を利用してください。")
        else:
            self.status_var.set("EXE{} のデータを読み込みました。".format(self.version))

    def _refresh_chip_filters(self) -> None:
        codes = sorted({chip.get("code", "") for chip in self.repository.chips(self.version) if chip.get("code")})
        self.code_combo.configure(values=["すべて"] + codes)
        if self.code_filter_var.get() not in ["すべて"] + codes:
            self.code_filter_var.set("すべて")

    def _refresh_chip_catalog(self) -> None:
        if not hasattr(self, "chip_tree"):
            return
        self.chip_tree.delete(*self.chip_tree.get_children())
        query = self.chip_search_var.get().strip().casefold()
        code = self.code_filter_var.get()
        chips = self.repository.chips(self.version)
        self._chip_order = {chip.get("id"): index for index, chip in enumerate(chips)}
        for chip in chips:
            if query and query not in chip.get("name", "").casefold():
                continue
            if code != "すべて" and chip.get("code") != code:
                continue
            source = "追加" if chip.get("source") == "custom_data.json" else "トレード表"
            self.chip_tree.insert("", END, iid=chip["id"], values=(chip.get("name"), chip.get("code"), source))

    def _refresh_program_catalog(self) -> None:
        if not hasattr(self, "program_tree"):
            return
        self.program_tree.delete(*self.program_tree.get_children())
        query = self.program_search_var.get().strip().casefold()
        programs = self.repository.programs(self.version)
        for program in programs:
            if query and query not in program.get("name", "").casefold():
                continue
            number = program.get("number")
            compression = "対応" if program.get("compression_supported") else "圧縮なし"
            shape = self.shape_store.get(program)
            shape_label = "{}/{}マス {}".format(
                len(shape["normal"]),
                len(shape["compressed"]),
                "サンプル" if shape.get("sample") else "編集済",
            )
            self.program_tree.insert(
                "",
                END,
                iid=program["id"],
                values=(
                    number if number is not None else "追加",
                    program.get("name"),
                    program.get("color"),
                    compression,
                    shape_label,
                ),
            )
        if self.version < 3:
            self.program_status_var.set("EXE1・2にはナビカスタマイザーがありません。")
        else:
            self.program_status_var.set(
                "{}件表示 / {}件収録 — NoはExcelの行順です。".format(
                    len(self.program_tree.get_children()), len(programs)
                )
            )

    def _add_selected_programs(self) -> None:
        if not hasattr(self, "program_tree"):
            return
        selected_ids = set(self.program_tree.selection())
        for program in self.repository.programs(self.version):
            if program.get("id") in selected_ids and program.get("name") not in self.selected_abilities:
                self.selected_abilities.append(program["name"])
        self._refresh_selected_abilities()
        if selected_ids:
            self.status_var.set("選択したナビカスを希望アビリティへ追加しました。")

    def _selected_program(self) -> Optional[dict]:
        if not hasattr(self, "program_tree"):
            return None
        selection = self.program_tree.selection()
        if not selection:
            return None
        program_id = selection[0]
        return next(
            (program for program in self.repository.programs(self.version) if program.get("id") == program_id),
            None,
        )

    def _edit_selected_program_shape(self) -> None:
        program = self._selected_program()
        if not program:
            messagebox.showinfo("形状編集", "ナビカス一覧からプログラムを選択してください。")
            return
        ShapeEditorDialog(self.root, self.shape_store, program, self._after_shape_saved)

    def _after_shape_saved(self) -> None:
        self.shape_store.reload()
        self._refresh_program_catalog()
        self._replace_selected_candidate()
        self.status_var.set("ナビカス形状を保存しました。")

    def _replace_selected_candidate(self) -> None:
        candidate = self.selected_candidate
        if not candidate:
            candidate = self._selected_candidate_record()
        if not candidate:
            self._draw_navicust_board(None)
            self.layout_status_var.set("候補生成タブで候補を選び、構築へ採用してください。")
            return
        layout = place_navicust(
            version=self.version,
            items=candidate.get("navicust", []),
            shape_store=self.shape_store,
            allow_exe6_overhang=bool(self.version == 6 and self.exe6_overhang_var.get()),
        )
        candidate["navicust_layout"] = layout
        annotate_candidate_effects(candidate)
        if self.selected_candidate and self.selected_candidate.get("id") == candidate.get("id"):
            self.selected_candidate["navicust_layout"] = deepcopy(layout)
            self.selected_candidate["effect_summary"] = deepcopy(candidate["effect_summary"])
        for current in self.candidates:
            if current.get("id") == candidate.get("id"):
                current["navicust_layout"] = deepcopy(layout)
                current["effect_summary"] = deepcopy(candidate["effect_summary"])
                break
        self._draw_navicust_board(layout, candidate.get("effect_summary"))
        self._refresh_candidate_row(candidate)

    def _clear_navicust_board(self) -> None:
        if self.selected_candidate:
            self.selected_candidate.pop("navicust_layout", None)
        self._draw_navicust_board(None)

    def _draw_navicust_board(self, layout: Optional[dict], effect_summary: Optional[dict] = None) -> None:
        if not hasattr(self, "navicust_canvas"):
            return
        canvas = self.navicust_canvas
        canvas.delete("all")
        show_overhang = bool(
            self.version == 6
            and (
                (layout or {}).get("allow_exe6_overhang")
                or (layout is None and self.exe6_overhang_var.get())
            )
        )
        grid_count = 7 if show_overhang else 5
        logical_start = -1 if show_overhang else 0
        canvas.update_idletasks()
        width = max(canvas.winfo_width(), 390)
        height = max(canvas.winfo_height(), 360)
        board_size = min(width - 24, height - 24)
        cell_size = board_size / grid_count
        offset_x = (width - board_size) / 2
        offset_y = 8

        def box(x: int, y: int) -> tuple:
            column = x - logical_start
            row = y - logical_start
            return (
                offset_x + column * cell_size,
                offset_y + row * cell_size,
                offset_x + (column + 1) * cell_size,
                offset_y + (row + 1) * cell_size,
            )

        for y in range(logical_start, logical_start + grid_count):
            for x in range(logical_start, logical_start + grid_count):
                inside = 0 <= x < 5 and 0 <= y < 5
                allowed_outer = show_overhang and (
                    (x in (-1, 5) and 0 <= y < 5) or (y in (-1, 5) and 0 <= x < 5)
                )
                disabled = not inside and not allowed_outer
                if disabled:
                    fill = "#D7D7D7"
                elif y == 2:
                    fill = "#DCEBFF"
                elif inside:
                    fill = "#FFFFFF"
                else:
                    fill = "#FFF1C9"
                canvas.create_rectangle(*box(x, y), fill=fill, outline="#7E8790", width=1)
                if disabled:
                    left, top, right, bottom = box(x, y)
                    canvas.create_line(left + 6, top + 6, right - 6, bottom - 6, fill="#A0A0A0")
                    canvas.create_line(right - 6, top + 6, left + 6, bottom - 6, fill="#A0A0A0")

        line_left, line_top, _line_right, line_bottom = box(logical_start, 2)
        _left, _top, line_right, _bottom = box(logical_start + grid_count - 1, 2)
        canvas.create_line(line_left, (line_top + line_bottom) / 2, line_right, (line_top + line_bottom) / 2, fill="#2878C7", width=4)

        color_map = {
            "R": "#E45757",
            "B": "#4F86C6",
            "G": "#58A96B",
            "Y": "#E3B341",
            "W": "#E8E8E8",
            "P": "#D878B5",
            "O": "#E68A3A",
        }
        placements = (layout or {}).get("placements", [])
        for number, placement in enumerate(placements, start=1):
            fill = color_map.get(str(placement.get("color", "")).upper(), "#8D8D8D")
            for x, y in placement.get("cells", []):
                left, top, right, bottom = box(int(x), int(y))
                canvas.create_rectangle(
                    left + 4,
                    top + 4,
                    right - 4,
                    bottom - 4,
                    fill=fill,
                    outline="#333333",
                    width=2,
                )
                canvas.create_text(
                    (left + right) / 2,
                    (top + bottom) / 2,
                    text=str(number),
                    fill="#111111" if str(placement.get("color", "")).upper() in ("W", "Y") else "#FFFFFF",
                    font=("Yu Gothic UI", max(9, int(cell_size / 4)), "bold"),
                )

        self.layout_detail.delete("1.0", END)
        if not layout:
            self.layout_status_var.set("候補を採用すると自動配置します。中央の青線がプログラムラインです。")
            return
        if not layout.get("placed"):
            self.layout_status_var.set("自動配置できません。形状を編集して再配置してください。")
        elif effect_summary and effect_summary.get("active_bugs"):
            self.layout_status_var.set("盤面へ配置済みです。構築に発生中のバグがあります。")
        elif effect_summary and effect_summary.get("suppressed_bugs"):
            self.layout_status_var.set("構築のバグはバグストッパーで抑制されています。")
        elif layout.get("bug_free"):
            self.layout_status_var.set("5×5盤面へ基本ルール内で配置できました。")
        else:
            self.layout_status_var.set("盤面へ配置できましたが、警告があります。")
        details = []
        for number, placement in enumerate(placements, start=1):
            mode = "圧縮" if placement.get("compressed") else "圧縮なし"
            details.append(
                "{}. {} [{}] / {} / 回転{}°{}".format(
                    number,
                    placement.get("name"),
                    placement.get("color"),
                    mode,
                    placement.get("rotation", 0),
                    " / サンプル形状" if placement.get("sample_shape") else "",
                )
            )
        if effect_summary and effect_summary.get("bug_stopper_active"):
            details.append(
                "バグストッパー: 有効（{}）".format(
                    "、".join(effect_summary.get("bug_stopper_sources", []))
                )
            )
        if effect_summary:
            details.extend(
                "発生バグ: {}".format(effect_record_label(bug))
                for bug in effect_summary.get("active_bugs", [])
                if bug.get("source_type") == "ナビカス"
            )
            details.extend(
                "抑制済み: {}".format(effect_record_label(bug))
                for bug in effect_summary.get("suppressed_bugs", [])
                if bug.get("source_type") == "ナビカス"
            )
        details.extend("注意: {}".format(warning) for warning in layout.get("warnings", []))
        self.layout_detail.insert("1.0", "\n".join(details))

    def _refresh_patch_card_catalog(self) -> None:
        if not hasattr(self, "patch_tree"):
            return
        self.patch_tree.delete(*self.patch_tree.get_children())
        self.patch_detail.delete("1.0", END)
        if self.version < 4:
            self.patch_status_var.set("改造カードはEXE4～6が対象です。")
            return
        query = self.patch_search_var.get().strip().casefold()
        cards = self.repository.patch_cards(self.version, include_banned=True)
        for card in cards:
            searchable = " ".join(
                [card.get("id", ""), card.get("name", ""), " ".join(card.get("traits", []))]
            ).casefold()
            if query and query not in searchable:
                continue
            limit = card.get("address") or "{}MB".format(card.get("capacity_mb", 0))
            self.patch_tree.insert(
                "",
                END,
                iid=card["id"],
                values=(
                    card.get("id"),
                    card.get("name"),
                    limit,
                    card.get("charge_shot") or "-",
                    "使用禁止" if card.get("banned") else "候補対象",
                ),
            )
        mode = "マスターズ候補に使用" if self.rule_var.get() == "マスターズ" else "シニアでは閲覧のみ"
        self.patch_status_var.set(
            "EXE{} 改造カード: {}件表示 / {}件収録（{}）".format(
                self.version, len(self.patch_tree.get_children()), len(cards), mode
            )
        )

    def _selected_patch_card(self) -> Optional[dict]:
        if not hasattr(self, "patch_tree"):
            return None
        selection = self.patch_tree.selection()
        if not selection:
            return None
        card_id = selection[0]
        return next(
            (
                card
                for card in self.repository.patch_cards(self.version, include_banned=True)
                if card.get("id") == card_id
            ),
            None,
        )

    def _show_patch_card_detail(self, _event: object = None) -> None:
        card = self._selected_patch_card()
        self.patch_detail.delete("1.0", END)
        if not card:
            return
        limit = card.get("address") or "{}MB".format(card.get("capacity_mb", 0))
        lines = ["{}  ({})".format(card.get("name"), limit), ""]
        records = patch_card_effects(card)
        if records:
            labels = {
                "effect": "効果",
                "drawback": "デメリット（バグストッパー対象外）",
                "bug": "バグ（バグストッパーで抑制可）",
            }
            lines.append("効果判定:")
            lines.extend("  - [{}] {}".format(labels[record["kind"]], record["text"]) for record in records)
        if card.get("charge_shot"):
            lines.extend(["", "CS: {}".format(card["charge_shot"])])
        if card.get("banned"):
            lines.extend(["", "このカードは既定の候補生成から除外されています。"])
        self.patch_detail.insert("1.0", "\n".join(lines))

    def _set_cs_from_selected_card(self) -> None:
        card = self._selected_patch_card()
        if not card:
            return
        if not card.get("charge_shot"):
            messagebox.showinfo("CS", "このカードにはCS変更データがありません。")
            return
        self.charge_shot_var.set(card["charge_shot"])
        self.status_var.set("CSを「{}」に設定しました。".format(card["charge_shot"]))

    def _add_selected_chip(self) -> None:
        selection = self.chip_tree.selection()
        if not selection:
            return
        quantity = max(1, int(self.add_quantity_var.get()))
        if folder_total(self.folder.values()) + quantity > 30:
            messagebox.showwarning("枚数超過", "フォルダは30枚までです。")
            return
        record_id = selection[0]
        chip = next((item for item in self.repository.chips(self.version) if item.get("id") == record_id), None)
        if not chip:
            return
        if record_id not in self.folder:
            self.folder[record_id] = dict(chip, quantity=0)
        self.folder[record_id]["quantity"] += quantity
        self._refresh_folder()

    def _refresh_folder(self) -> None:
        self.folder_tree.delete(*self.folder_tree.get_children())
        order = getattr(self, "_chip_order", {})
        fallback = len(order) + 1
        for record_id, item in sorted(
            self.folder.items(), key=lambda pair: order.get(pair[0], fallback)
        ):
            self.folder_tree.insert(
                "", END, iid=record_id, values=(item.get("name"), item.get("code"), item.get("quantity", 0))
            )
        total = folder_total(self.folder.values())
        self.folder_status_var.set("{}/30枚".format(total))
        validation = validate_folder(self.version, list(self.folder.values()))
        messages = validation["errors"] + validation["warnings"]
        self.folder_validation_label.configure(
            text="\n".join(messages[:4]) or "基本チェック: 問題なし",
            style="Danger.TLabel" if validation["errors"] else "Subtle.TLabel",
        )

    def _change_folder_quantity(self, delta: int) -> None:
        selection = self.folder_tree.selection()
        if not selection:
            return
        record_id = selection[0]
        if delta > 0 and folder_total(self.folder.values()) >= 30:
            return
        item = self.folder.get(record_id)
        if not item:
            return
        item["quantity"] = int(item.get("quantity", 0)) + delta
        if item["quantity"] <= 0:
            self.folder.pop(record_id, None)
        self._refresh_folder()

    def _remove_folder_item(self) -> None:
        for record_id in self.folder_tree.selection():
            self.folder.pop(record_id, None)
        self._refresh_folder()

    def _clear_folder(self) -> None:
        if self.folder and messagebox.askyesno("フォルダ消去", "現在のフォルダをすべて消去しますか？"):
            self.folder.clear()
            self._refresh_folder()

    def _refresh_customization_sources(self) -> None:
        include_cards = self.version >= 4 and self.rule_var.get() == "マスターズ"
        self._ability_options = self.repository.ability_options(self.version, include_cards)
        self.cs_combo.configure(values=[""] + self.repository.charge_shot_options(self.version))
        self._refresh_patch_card_catalog()
        self._refresh_ability_list()
        self._refresh_selected_abilities()
        if hasattr(self, "candidate_tree"):
            self.candidate_tree.delete(*self.candidate_tree.get_children())
            self.candidate_detail.delete("1.0", END)

    def _refresh_ability_list(self) -> None:
        if not hasattr(self, "available_ability_list"):
            return
        query = self.ability_search_var.get().strip().casefold()
        self.available_ability_list.delete(0, END)
        for ability in getattr(self, "_ability_options", []):
            if not query or query in ability.casefold():
                self.available_ability_list.insert(END, ability)

    def _refresh_selected_abilities(self) -> None:
        self.selected_ability_list.delete(0, END)
        for ability in self.selected_abilities:
            self.selected_ability_list.insert(END, ability)

    def _add_abilities(self) -> None:
        for index in self.available_ability_list.curselection():
            ability = self.available_ability_list.get(index)
            if ability not in self.selected_abilities:
                self.selected_abilities.append(ability)
        self._refresh_selected_abilities()

    def _remove_abilities(self) -> None:
        values = {self.selected_ability_list.get(index) for index in self.selected_ability_list.curselection()}
        self.selected_abilities = [ability for ability in self.selected_abilities if ability not in values]
        self._refresh_selected_abilities()

    def _generate_candidates(self) -> None:
        if self.version < 3:
            messagebox.showinfo("対象外", "EXE1・2にはナビカスタマイザーがありません。")
            return
        self.candidates = generate_candidates(
            version=self.version,
            rule_class=self.rule_var.get(),
            charge_shot=self.charge_shot_var.get(),
            abilities=self.selected_abilities,
            programs=self.repository.programs(self.version),
            patch_cards=self.repository.patch_cards(self.version),
            maximum=max(10, int(self.maximum_var.get())),
        )
        self.candidate_tree.delete(*self.candidate_tree.get_children())
        for candidate in self.candidates:
            candidate["navicust_layout"] = place_navicust(
                version=self.version,
                items=candidate.get("navicust", []),
                shape_store=self.shape_store,
                allow_exe6_overhang=bool(self.version == 6 and self.exe6_overhang_var.get()),
            )
            annotate_candidate_effects(candidate)
            self.candidate_tree.insert(
                "",
                END,
                iid=candidate["id"],
                values=self._candidate_values(candidate),
            )
        self.status_var.set("{}件の組合せ候補を生成しました。".format(len(self.candidates)))
        if self.candidates:
            self.candidate_tree.selection_set(self.candidates[0]["id"])
            self.candidate_tree.focus(self.candidates[0]["id"])
            self._show_candidate_detail()

    def _candidate_values(self, candidate: dict) -> tuple:
        programs = "、".join(item.get("name", "") for item in candidate["navicust"]) or "なし"
        cards = "、".join(item.get("name", "") for item in candidate["patch_cards"]) or "なし"
        compressed_count = sum(1 for item in candidate["navicust"] if item.get("compressed"))
        compression = (
            "{}/{}".format(compressed_count, len(candidate["navicust"]))
            if candidate["navicust"]
            else "-"
        )
        layout = candidate.get("navicust_layout") or {}
        if not candidate.get("complete"):
            status = "不足"
        elif not layout.get("placed"):
            status = "配置不可"
        elif (candidate.get("effect_summary") or {}).get("active_bugs"):
            status = "バグあり"
        elif (candidate.get("effect_summary") or {}).get("suppressed_bugs"):
            status = "OK（抑制）"
        else:
            status = "OK"
        return (
            status,
            programs,
            cards,
            compression,
            "、".join(candidate["missing"]) or "なし",
        )

    def _refresh_candidate_row(self, candidate: dict) -> None:
        if not hasattr(self, "candidate_tree") or not self.candidate_tree.exists(candidate.get("id", "")):
            return
        self.candidate_tree.item(candidate["id"], values=self._candidate_values(candidate))
        if candidate["id"] in self.candidate_tree.selection():
            self._show_candidate_detail()

    def _selected_candidate_record(self) -> Optional[dict]:
        selection = self.candidate_tree.selection()
        if not selection:
            return None
        candidate_id = selection[0]
        return next((item for item in self.candidates if item.get("id") == candidate_id), None)

    def _show_candidate_detail(self, _event: object = None) -> None:
        candidate = self._selected_candidate_record()
        self.candidate_detail.delete("1.0", END)
        if candidate:
            self.candidate_detail.insert("1.0", candidate_description(candidate))
            self._draw_navicust_board(candidate.get("navicust_layout"), candidate.get("effect_summary"))

    def _adopt_candidate(self) -> None:
        candidate = self._selected_candidate_record()
        if not candidate:
            return
        self.selected_candidate = deepcopy(candidate)
        self._draw_navicust_board(
            self.selected_candidate.get("navicust_layout"),
            self.selected_candidate.get("effect_summary"),
        )
        self.status_var.set("候補 {} を現在の構築へ採用しました。".format(candidate["id"]))

    def _snapshot(self) -> dict:
        current = deepcopy(self.build)
        order = getattr(self, "_chip_order", {})
        fallback = len(order) + 1
        ordered_folder = [
            deepcopy(item)
            for record_id, item in sorted(
                self.folder.items(), key=lambda pair: order.get(pair[0], fallback)
            )
        ]
        current.update(
            {
                "name": self.name_var.get().strip(),
                "version": self.version,
                "rule_class": self.rule_var.get(),
                "charge_shot": self.charge_shot_var.get().strip(),
                "abilities": list(self.selected_abilities),
                "folder": ordered_folder,
                "selected_candidate": deepcopy(self.selected_candidate),
                "notes": self.notes_text.get("1.0", END).rstrip(),
                "updated_at": utc_now(),
            }
        )
        return current

    def _save_build(self) -> None:
        snapshot = self._snapshot()
        if not snapshot["name"]:
            messagebox.showwarning("構築名", "構築名を入力してください。")
            return
        self.build = self.build_store.save(snapshot)
        self._refresh_saved_builds()
        self.status_var.set("「{}」を保存しました。".format(self.build["name"]))

    def _save_as(self) -> None:
        suggested = self.name_var.get().strip() or "新しい構築"
        name = simpledialog.askstring("名前を付けて保存", "新しい構築名", initialvalue=suggested, parent=self.root)
        if not name:
            return
        snapshot = self._snapshot()
        snapshot["id"] = str(uuid.uuid4())
        snapshot["name"] = name.strip()
        snapshot["created_at"] = utc_now()
        self.name_var.set(snapshot["name"])
        self.build = self.build_store.save(snapshot)
        self._refresh_saved_builds()
        self.status_var.set("「{}」を新規保存しました。".format(snapshot["name"]))

    def _new_build(self) -> None:
        self._load_build(new_build())
        self.status_var.set("新しい構築を開始しました。")

    def _delete_current_build(self) -> None:
        build_id = self.build.get("id")
        if not build_id or not self.build_store.get(build_id):
            messagebox.showinfo("削除", "現在の構築はまだ保存されていません。")
            return
        if messagebox.askyesno("構築削除", "「{}」を削除しますか？".format(self.name_var.get())):
            self.build_store.delete(build_id)
            self._refresh_saved_builds()
            self._load_build(new_build())

    def _export_build(self) -> None:
        filename = "{}.json".format((self.name_var.get().strip() or "adkore_build").replace("/", "_"))
        destination = filedialog.asksaveasfilename(
            title="構築JSONを書き出す",
            defaultextension=".json",
            initialfile=filename,
            filetypes=[("JSON", "*.json")],
        )
        if not destination:
            return
        with Path(destination).open("w", encoding="utf-8", newline="\n") as handle:
            json.dump(self._snapshot(), handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        self.status_var.set("構築JSONを書き出しました。")

    def _import_build(self) -> None:
        source = filedialog.askopenfilename(
            title="構築JSONを読み込む",
            filetypes=[("JSON", "*.json"), ("すべてのファイル", "*.*")],
            parent=self.root,
        )
        if not source:
            return
        try:
            with Path(source).open("r", encoding="utf-8") as handle:
                imported = validate_build_payload(json.load(handle))
        except (OSError, ValueError, json.JSONDecodeError) as error:
            messagebox.showerror("構築JSON読込エラー", str(error), parent=self.root)
            return
        now = utc_now()
        imported["id"] = str(uuid.uuid4())
        imported["created_at"] = now
        imported["updated_at"] = now
        self._load_build(imported)
        self.status_var.set("構築JSONを読み込みました。保存すると新しい構築として登録されます。")

    def _refresh_saved_builds(self) -> None:
        if not hasattr(self, "saved_tree"):
            return
        self.saved_tree.delete(*self.saved_tree.get_children())
        for build in self.build_store.list_builds():
            updated = build.get("updated_at", "").replace("T", " ")[:19]
            self.saved_tree.insert(
                "",
                END,
                iid=build["id"],
                values=(build.get("name"), "EXE{}".format(build.get("version")), build.get("rule_class"), updated),
            )

    def _load_selected_saved(self) -> None:
        selection = self.saved_tree.selection()
        if not selection:
            return
        build = self.build_store.get(selection[0])
        if build:
            self._load_build(build)
            self.notebook.select(0)
            self.status_var.set("「{}」を読み込みました。".format(build.get("name")))

    def _load_build(self, build: dict) -> None:
        self.build = deepcopy(build)
        self._changing_version = True
        self.version_var.set("EXE{}".format(build.get("version", 1)))
        self.rule_var.set(build.get("rule_class", "通常"))
        self._changing_version = False
        self.name_var.set(build.get("name", ""))
        self.charge_shot_var.set(build.get("charge_shot", ""))
        self.folder = {item["id"]: deepcopy(item) for item in build.get("folder", []) if item.get("id")}
        self.selected_abilities = list(build.get("abilities", []))
        self.selected_candidate = deepcopy(build.get("selected_candidate"))
        self.notes_text.delete("1.0", END)
        self.notes_text.insert("1.0", str(build.get("notes") or ""))
        self.candidates = []
        self._refresh_for_version()

    def _delete_selected_saved(self) -> None:
        selection = self.saved_tree.selection()
        if not selection:
            return
        build = self.build_store.get(selection[0])
        if build and messagebox.askyesno("構築削除", "「{}」を削除しますか？".format(build.get("name"))):
            self.build_store.delete(selection[0])
            self._refresh_saved_builds()

    def _open_custom_data(self) -> None:
        self.repository.ensure_custom_file()
        try:
            os.startfile(str(self.repository.custom_path))  # type: ignore[attr-defined]
        except (AttributeError, OSError):
            messagebox.showinfo("ユーザーデータ", str(self.repository.custom_path))

    def _choose_recording_storage_root(self) -> None:
        current = self.recording_root_var.get().strip()
        initial = current if current and Path(current).is_dir() else str(Path.home())
        selected = filedialog.askdirectory(
            title="録画・大容量データの保存先を選択",
            initialdir=initial,
            mustexist=False,
            parent=self.root,
        )
        if not selected:
            return
        self.recording_root_var.set(selected)
        self._save_recording_storage_root()

    def _save_recording_storage_root(self) -> bool:
        try:
            root = self.recording_storage.set_root(self.recording_root_var.get())
        except (OSError, ValueError) as error:
            messagebox.showwarning("録画保存先", str(error), parent=self.root)
            return False
        self.recording_root_var.set(str(root))
        self.recording_storage_status_var.set(self.recording_storage.status_text())
        self.status_var.set("録画・大容量データの保存先を設定しました。")
        return True

    def recording_output_directory(self, category: str = "command") -> Path:
        """Return the configured external output directory for a recorder."""

        return self.recording_storage.output_directory(category, create=True)

    def _open_command_recording_directory(self) -> None:
        try:
            destination = self.recording_output_directory("command")
            os.startfile(str(destination))  # type: ignore[attr-defined]
        except ValueError as error:
            messagebox.showwarning("コマンド録画先", str(error), parent=self.root)
        except (AttributeError, OSError):
            messagebox.showinfo(
                "コマンド録画先",
                str(self.recording_storage.root or "未設定"),
                parent=self.root,
            )

    def _reload_data(self) -> None:
        try:
            self.repository.reload()
        except (OSError, ValueError, json.JSONDecodeError) as error:
            messagebox.showerror("データ読込エラー", str(error))
            return
        self._refresh_for_version()
        self._refresh_custom_chips()
        self.status_var.set("データを再読み込みしました。")

    def _add_custom_chip(self) -> None:
        version = int(self.custom_version_var.get().replace("EXE", ""))
        mb_text = self.custom_mb_var.get().strip()
        try:
            mb = int(mb_text) if mb_text else None
            self.repository.add_custom_chip(
                version=version,
                name=self.custom_name_var.get(),
                code=self.custom_code_var.get(),
                chip_class=self.custom_class_var.get() or None,
                mb=mb,
            )
        except ValueError as error:
            messagebox.showwarning("追加データ", str(error))
            return
        self.custom_name_var.set("")
        self.custom_code_var.set("")
        self.custom_class_var.set("")
        self.custom_mb_var.set("")
        self._refresh_custom_chips()
        self._refresh_for_version()
        self.status_var.set("カスタムチップを追加しました。")

    def _refresh_custom_chips(self) -> None:
        if not hasattr(self, "custom_chip_tree"):
            return
        self.custom_chip_tree.delete(*self.custom_chip_tree.get_children())
        for chip in self.repository.custom_chips():
            self.custom_chip_tree.insert(
                "",
                END,
                iid=chip["id"],
                values=(
                    "EXE{}".format(chip.get("version")),
                    chip.get("name"),
                    chip.get("code"),
                    chip.get("chip_class") or "未設定",
                    chip.get("mb") if chip.get("mb") is not None else "未設定",
                ),
            )
        chip_count = sum(len(self.repository.chips(version)) for version in range(1, 7))
        program_count = sum(len(self.repository.programs(version)) for version in range(1, 7))
        card_count = sum(len(self.repository.patch_cards(version, include_banned=True)) for version in range(4, 7))
        self.data_summary_var.set("チップ {:,} / ナビカス {:,} / 改造カード {:,}".format(chip_count, program_count, card_count))

    def _delete_custom_chip(self) -> None:
        selection = self.custom_chip_tree.selection()
        if not selection:
            return
        record_id = selection[0]
        record = next((item for item in self.repository.custom_chips() if item.get("id") == record_id), None)
        if not record:
            return
        if messagebox.askyesno("追加チップ削除", "「{} {}」を削除しますか？".format(record.get("name"), record.get("code"))):
            self.repository.delete_custom_chip(int(record.get("version")), record_id)
            self._refresh_custom_chips()
            self._refresh_for_version()


def run() -> None:
    root = tk.Tk()
    AdkoreApp(root)
    root.mainloop()
