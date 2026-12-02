; Дополнительные шаги установщика Shelter (NSIS-хуки Tauri)

!include nsDialogs.nsh
Var ShelterOptionsSeen
Var ShelterAutoCheck
Var ShelterResetCheck
Var ShelterAutoState
Var ShelterResetState

Page custom ShelterOptions ShelterOptionsLeave

Function ShelterOptions
  ClearErrors
  ${GetOptions} $CMDLINE "/P" $0
  ${IfNot} ${Errors}
    Abort
  ${EndIf}
  ClearErrors
  ${GetOptions} $CMDLINE "/UPDATE" $0
  ${IfNot} ${Errors}
    Abort
  ${EndIf}
  ${If} $ShelterOptionsSeen != 1
    StrCpy $ShelterAutoState 0
    StrCpy $ShelterResetState 0
    ClearErrors
    FileOpen $0 "$INSTDIR\core\update-policy" r
    ${IfNot} ${Errors}
      FileRead $0 $1 2
      FileClose $0
      ${If} $1 == "on"
        StrCpy $ShelterAutoState 1
      ${EndIf}
    ${EndIf}
  ${EndIf}
  nsDialogs::Create 1018
  Pop $0
  ${If} $0 == error
    Abort
  ${EndIf}
  ${If} $LANGUAGE == 1049
    !insertmacro MUI_HEADER_TEXT "Параметры Shelter" "Обновления и пользовательский профиль"
    StrCpy $1 "Скачивать обновления автоматически"
    StrCpy $2 "Начать с чистого профиля"
    StrCpy $3 "Обновления скачиваются в фоне и устанавливаются при выходе через меню Shelter в трее."
    StrCpy $4 "Чтобы сохранить настройки и данные, установите обновление поверх текущей версии. Чистый профиль переносит данные в резервную папку при первом запуске."
  ${Else}
    !insertmacro MUI_HEADER_TEXT "Shelter options" "Updates and your profile"
    StrCpy $1 "Download updates automatically"
    StrCpy $2 "Start with a fresh profile"
    StrCpy $3 "Updates download in the background and install when you quit Shelter from the tray."
    StrCpy $4 "Installing over your existing version keeps your settings and data. A fresh profile moves the previous profile into a backup folder on first launch."
  ${EndIf}
  ${NSD_CreateCheckbox} 0 10u 100% 12u $1
  Pop $ShelterAutoCheck
  ${NSD_SetState} $ShelterAutoCheck $ShelterAutoState
  ${NSD_CreateLabel} 12u 28u -12u 29u $3
  Pop $0
  ${NSD_CreateCheckbox} 0 70u 100% 12u $2
  Pop $ShelterResetCheck
  ${NSD_SetState} $ShelterResetCheck $ShelterResetState
  ${NSD_CreateLabel} 12u 88u -12u 40u $4
  Pop $0
  nsDialogs::Show
FunctionEnd

Function ShelterOptionsLeave
  StrCpy $ShelterOptionsSeen 1
  ${NSD_GetState} $ShelterAutoCheck $ShelterAutoState
  ${NSD_GetState} $ShelterResetCheck $ShelterResetState
FunctionEnd

!macro NSIS_HOOK_POSTINSTALL
  ${If} $ShelterOptionsSeen == 1
  ${AndIf} $UpdateMode <> 1
    ClearErrors
    FileOpen $0 "$INSTDIR\core\update-policy" w
    ${IfNot} ${Errors}
      ${If} $ShelterAutoState == ${BST_CHECKED}
        FileWrite $0 "on"
      ${Else}
        FileWrite $0 "off"
      ${EndIf}
      FileClose $0
    ${EndIf}
    ${If} $ShelterResetState == ${BST_CHECKED}
      ClearErrors
      FileOpen $0 "$INSTDIR\core\.reset-shelter-profile" w
      ${IfNot} ${Errors}
        FileClose $0
      ${EndIf}
    ${Else}
      Delete "$INSTDIR\core\.reset-shelter-profile"
    ${EndIf}
  ${EndIf}
!macroend

!macro NSIS_HOOK_POSTUNINSTALL
  ${If} $UpdateMode <> 1
  ; Автозапуск — чтобы не осталось записи на удалённый файл.
  DeleteRegValue HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "Jarvis"
  DeleteRegValue HKCU "Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run" "Jarvis"

  ; Сохранить пользовательский профиль и его компоненты для повторной установки.
  ${If} $DeleteAppDataCheckboxState = 1
    RMDir /r "$INSTDIR\core\data"
    RMDir /r "$INSTDIR\core\runtime"
    RMDir /r "$INSTDIR\core\models"
    RMDir /r "$INSTDIR\core\logs"
    RMDir /r "$INSTDIR\core\__pycache__"
    Delete "$INSTDIR\core\config.yaml"
    Delete "$INSTDIR\core\update-policy"
  ${EndIf}
  RMDir "$INSTDIR\core"
  ${EndIf}
!macroend
