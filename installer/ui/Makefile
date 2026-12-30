# SPDX-License-Identifier: BSD-2-Clause-Patent
# The installer's interface: make LVGL=folder CJSON=folder OUT=folder [CC=...] [FLAGS=-DUI_DEVICE] [LINK=-static]
HERE := $(dir $(lastword $(MAKEFILE_LIST)))
# Sorted: a folder lists its files in an order of its own, and the linker keeps it, so the program would differ from build to build.
SRCS := $(sort $(shell find $(LVGL)/src -name '*.c')) $(CJSON)/cJSON.c $(HERE)main.c $(HERE)ui.c
name = $(OUT)/$(patsubst %.c,%.o,$(subst /,_,$(1)))
$(OUT)/installer-ui: $(foreach s,$(SRCS),$(call name,$(s)))
	$(CC) -o $@ $^ $(LINK) -Wl,--gc-sections -lm -lpthread
define rule
$(call name,$(1)): $(1) $(wildcard $(HERE)*.h) | $(OUT)
	@$(CC) -std=gnu11 -O2 -g0 -w -ffunction-sections -fdata-sections -DLV_CONF_INCLUDE_SIMPLE -ffile-prefix-map=$(LVGL)=lvgl $(FLAGS) -I$(HERE) -I$(LVGL) -I$(CJSON) -c $$< -o $$@
endef
$(OUT):
	mkdir -p $@
$(foreach s,$(SRCS),$(eval $(call rule,$(s))))
