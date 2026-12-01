export const BUILTIN_CALIBRATION_PRESETS = [
  {
    "resolution": "1920x1080",
    "scale": "100%",
    "mode": "Fullscreen",
    "monitor": "1920x1080 (16:9) - the reference monitor",
    // The client area the coordinates were measured on. The macro re-projects
    // them onto the client area of the machine that applies the preset, so the
    // same file works on another resolution, scale or window mode.
    "client_rect": [
      0,
      0,
      1920,
      1080
    ],
    "calibrations": {
      "amount_box": [
        566,
        577
      ],
      "claim_quest_button": [
        618,
        770
      ],
      "collections_button": [
        35,
        463
      ],
      "exit_collections_button": [
        386,
        126
      ],
      "chat_hover_pos": [
        70,
        192
      ],
      "chat_tab_ocr_pos": [
        8,
        62,
        475,
        40
      ],
      "chat_here_tab_pos": [24, 82],
      "chat_close_button": [
        140,
        35
      ],
      "chat_box_ocr_pos": [
        8,
        101,
        474,
        269
      ],
      "quest_menu": [
        38,
        624
      ],
      "quest1_button": [
        1100,
        524
      ],
      "quest2_button": [
        1104,
        595
      ],
      "quest3_button": [
        1101,
        677
      ],
      "quest_reroll_button": [
        623,
        585
      ],
      "merchant_open_button": [
        654,
        946
      ],
      "jester_exchange_button": [
        638,
        660
      ],
      "merchant_dialogue_box": [
        768,
        836
      ],
      "purchase_amount_button": [
        1044,
        611
      ],
      "purchase_button": [
        982,
        666
      ],
      "autobuy_set_to_max_button": [
        1000,
        446
      ],
      "jester_exchange_set_to_max_button": [
        1220,
        445
      ],
      "first_item_merchant_slot_pos": [
        952,
        719
      ],
      "merchant_close_button": [
        1809,
        346
      ],
      "merchant_name_ocr_pos": [
        730,
        683,
        276,
        52
      ],
      "item_name_ocr_pos": [
        1104,
        368,
        369,
        35
      ],
      "glitched_menu_button": [
        37,
        674
      ],
      "glitched_settings_button": [
        0,
        0
      ],
      "glitched_buff_enable_button": [
        0,
        0
      ],
      "aura_menu": [
        28,
        401
      ],
      "aura_search_bar": [
        809,
        361
      ],
      "first_aura_slot_pos": [
        821,
        437
      ],
      "equip_aura_button": [
        623,
        637
      ],
      "inventory_close_button": [
        1413,
        301
      ],
      "fishing_bar_region": [
        757,
        762,
        405,
        21
      ],
      "fishing_detect_pixel": [
        1176,
        836
      ],
      "fishing_click_position": [
        862,
        843
      ],
      "fishing_midbar_sample_pos": [
        955,
        767
      ],
      "fishing_close_button_pos": [
        1113,
        342
      ],
      "fishing_flarg_dialogue_box": [
        1046,
        782
      ],
      "fishing_shop_open_button": [
        616,
        938
      ],
      "fishing_shop_sell_tab": [
        1285,
        312
      ],
      "fishing_shop_close_button": [
        1458,
        269
      ],
      "fishing_shop_first_fish": [
        827,
        404
      ],
      "fishing_shop_sell_all_button": [
        662,
        799
      ],
      "fishing_confirm_sell_all_button": [
        800,
        619
      ],
      "memory_match_grid_region": [
        779,
        322,
        534,
        461
      ],
      "memory_match_start_button": [
        963,
        608
      ],
      "memory_match_close_button": [
        956,
        838
      ],
      "autoroll_status_region": [
        0,
        0,
        0,
        0
      ],
      "autoroll_toggle_button": [
        0,
        0
      ],
      "eden_contract_extra1_button": [
        0,
        0
      ],
      "eden_contract_extra2_button": [
        0,
        0
      ],
      "inventory_menu": [
        32,
        515
      ],
      "items_tab": [
        1272,
        337
      ],
      "search_bar": [
        828,
        369
      ],
      "first_item_inventory_slot_pos": [
        846,
        480
      ],
      "use_button": [
        687,
        581
      ],
      "reconnect_start_button": [
        244,
        1003
      ],
      "first_item_slot_ocr_pos": [
        805,
        433,
        87,
        89
      ],
      "potion_items_tab": [
        1507,
        227
      ],
      "potion_search_bar": [
        1448,
        264
      ],
      "potion_first_potion_slot_pos": [
        1512,
        332
      ],
      "potion_recipe_button": [
        200,
        815
      ],
      "potion_auto_add_button": [
        426,
        813
      ]
    }
  }
] as const;
