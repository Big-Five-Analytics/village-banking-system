from rest_framework import serializers
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.audit.services import record

from .models import LegalDocument
from .services import accept_documents, current_required_documents, outstanding_documents


class LegalDocumentSerializer(serializers.ModelSerializer):
    class Meta:
        model = LegalDocument
        fields = ["id", "doc_type", "version", "title", "body", "content_hash", "effective_at", "published_at"]


class CurrentDocumentsView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        docs = current_required_documents()
        data = LegalDocumentSerializer(docs, many=True).data
        if request.user.is_authenticated:
            pending = {d.id for d in outstanding_documents(request.user)}
            for item, doc in zip(data, docs):
                item["accepted"] = doc.id not in pending
        return Response(data)


class AcceptDocumentsView(APIView):
    permission_classes = [IsAuthenticated]

    class Input(serializers.Serializer):
        document_ids = serializers.ListField(child=serializers.UUIDField(), allow_empty=False)

    def post(self, request):
        data = self.Input(data=request.data)
        data.is_valid(raise_exception=True)
        accepted = accept_documents(request.user, data.validated_data["document_ids"])
        for acceptance in accepted:
            record(request.user, "legal.accepted", acceptance.document, request=request, method=acceptance.method)
        return Response({"accepted": [str(a.document_id) for a in accepted]})
