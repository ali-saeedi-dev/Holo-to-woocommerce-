USE Holoo1;
GO
CREATE OR ALTER TRIGGER dbo.trg_Article_Exist_Change
ON dbo.Article
AFTER INSERT, UPDATE
AS
BEGIN
    SET NOCOUNT ON;
    IF (NOT UPDATE(Exist)) RETURN;

    ;WITH changed AS (
        SELECT
            i.A_Name,
            CAST(ROUND(COALESCE(d.Exist, 0), 0) AS INT) AS Exist_Old,
            CAST(ROUND(COALESCE(i.Exist, 0), 0) AS INT) AS Exist_New
        FROM inserted AS i
        LEFT JOIN deleted  AS d
               ON d.A_Code = i.A_Code
        WHERE ISNULL(CAST(ROUND(d.Exist, 0) AS INT), 0)
            <> ISNULL(CAST(ROUND(i.Exist, 0) AS INT), 0)
    )
    INSERT dbo.InventoryChangeQueue (A_Name, Exist_Old, Exist_New, Diff)
    SELECT A_Name, Exist_Old, Exist_New, Exist_New - Exist_Old
    FROM changed;
END
GO
