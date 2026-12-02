import { useEffect, useRef, useState } from "react";
import { Modal } from "../../components/Modal";
import { MAX_ERRORS_SHOWN, describeError, planLimitError } from "./paste";
import { pasteCells } from "./tablesApi";

// Подтверждение вставки диапазона и массовой правки (этап 10). Сначала сервер проверяет всё «вхолостую» (dry_run:
// права, значения, версии строк), и окно показывает, что получится; «Вставить» записывает одной транзакцией — все ячейки
// или ни одной. Ошибки приходят по ячейкам, а не по первой; они же подсвечиваются в таблице (onErrors).
export function PasteDialog({ token, source, plan, columns, onErrors, onClose, onDone }) {
    const limitError = planLimitError(plan);
    const blocked = plan.errors.length > 0 || Boolean(limitError);
    const [phase, setPhase] = useState(blocked ? "failed" : "checking"); // checking | ready | applying | failed
    const [serverErrors, setServerErrors] = useState([]);
    const [requestError, setRequestError] = useState(null);
    const seqRef = useRef(0);

    const errors = [...plan.errors, ...serverErrors];

    useEffect(() => { onErrors?.(errors); }, [plan, serverErrors]); // eslint-disable-line react-hooks/exhaustive-deps

    useEffect(() => {
        if (blocked) return undefined;
        const id = ++seqRef.current;
        pasteCells(token, source, { rows: plan.rows, dryRun: true })
            .then(result => {
                if (seqRef.current !== id) return;
                if (result.errors.length) { setServerErrors(result.errors); setPhase("failed"); } else setPhase("ready");
            })
            .catch(e => { if (seqRef.current === id) { setRequestError(e.message); setPhase("failed"); } });
        return () => { seqRef.current += 1; };
    }, [token, source, plan, blocked]);

    const apply = async () => {
        const id = ++seqRef.current;
        setPhase("applying");
        setRequestError(null);
        try {
            const result = await pasteCells(token, source, { rows: plan.rows, dryRun: false });
            if (seqRef.current !== id) return;
            if (result.applied) { onDone(result); return; }
            setServerErrors(result.errors);
            setPhase("failed");
        } catch (e) {
            if (seqRef.current !== id) return;
            setRequestError(e.message);
            setPhase("failed");
        }
    };

    const notes = [];
    if (plan.unchanged) notes.push(`Без изменений: ${plan.unchanged}`);
    if (plan.skippedRows) notes.push(`Не поместилось строк: ${plan.skippedRows}`);
    if (plan.skippedCols) notes.push(`Не поместилось колонок: ${plan.skippedCols}`);
    if (plan.readOnly.length) notes.push(`Только для чтения, пропущены: ${plan.readOnly.join(", ")}`);

    return (
        <Modal title="Вставка в таблицу" onClose={onClose} width={560}>
            <p className="tbl-modal-text">
                Будет записано ячеек: <b>{plan.cells}</b> в строках: <b>{plan.rows.length}</b>. Запись одной транзакцией:
                если не подойдёт хоть одна ячейка, не запишется ничего.
            </p>
            {notes.length > 0 && <ul className="tbl-paste-notes">{notes.map(n => <li key={n}>{n}</li>)}</ul>}
            {phase === "checking" && <div className="tbl-hint">⏳ Проверяю…</div>}
            {phase === "ready" && <div className="tbl-hint">✔ Проверено: все значения подходят, права есть.</div>}
            {limitError && <div className="alert" role="alert">{limitError}</div>}
            {requestError && <div className="alert" role="alert">{requestError}</div>}
            {errors.length > 0 && (
                <div className="alert" role="alert">
                    <div>Не подошло ячеек: {errors.length}. Исправьте их и вставьте снова.</div>
                    <ul className="tbl-paste-errors">
                        {errors.slice(0, MAX_ERRORS_SHOWN).map((e, i) => <li key={`${e.row_id}:${e.field}:${i}`}>{describeError(e, columns)}</li>)}
                    </ul>
                    {errors.length > MAX_ERRORS_SHOWN && <div>…и ещё {errors.length - MAX_ERRORS_SHOWN}</div>}
                </div>
            )}
            <div className="tbl-modal-actions">
                <button type="button" className="btn btn-ghost" onClick={onClose}>{phase === "failed" ? "Закрыть" : "Отмена"}</button>
                <button type="button" className="btn btn-primary" disabled={phase !== "ready"} onClick={apply}>
                    {phase === "applying" ? "Записываю…" : "Вставить"}
                </button>
            </div>
        </Modal>
    );
}
